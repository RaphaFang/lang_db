"""Fill in synonyms and antonyms for older words that have none.

  python3 -m widget_srs.fill_relations --try 8   # print results only, write nothing
  python3 -m widget_srs.fill_relations           # do all; saved per batch, safe to rerun

Only touches words whose relations have no synonyms key. "None" is stored as an empty
list, so a rerun does not ask again and never overwrites existing content.
"""

import json
import sys

from pydantic import BaseModel

from . import llm, review

BATCH = 8

SYSTEM = """You are an expert in English vocabulary. The user gives you English words or phrases with a Chinese definition.
For each one, using the meaning given in the definition, list:
- synonyms: 2-4 English words or phrases with a similar meaning; an empty list if none fit
- antonyms: up to 3 English words that truly mean the opposite; an empty list if there is no clear antonym, do not force one

Rules:
- Only real, correctly spelled English words. Words only, no explanations, no Chinese.
- Do not list the word itself or its inflected forms.
- Match the part of speech of the original word.
- Copy the input into the "word" field exactly, even if it is misspelled.
- Keep the input order and return exactly as many items as the input."""


class Item(BaseModel):
    word: str
    synonyms: list[str]
    antonyms: list[str]


class Items(BaseModel):
    items: list[Item]


def clean(word, words, limit):
    """Drop blanks, duplicates, the word itself and anything with Chinese in it."""
    out = []
    for w in (w.strip() for w in words):
        if w and w.isascii() and w.lower() != word.lower() and w not in out:
            out.append(w)
    return out[:limit]


def ask(rows):
    """[(id, word, definition), ...] -> [(id, word, {"synonyms", "antonyms"}), ...]"""
    prompt = "\n".join(f"{i}. {w}: {d}" for i, (_, w, d) in enumerate(rows, 1))
    items = llm.structured(SYSTEM, prompt, Items).items
    got, want = [x.word.strip().lower() for x in items], [r[1].lower() for r in rows]
    if got != want:
        raise ValueError(f"The model returned different words: {got} != {want}")
    return [
        (
            wid,
            word,
            {
                # the model sometimes lists a word on both sides; the antonym is more reliable
                "synonyms": clean(
                    word, [s for s in x.synonyms if s not in x.antonyms], 4
                ),
                "antonyms": clean(word, x.antonyms, 3),
            },
        )
        for (wid, word, _), x in zip(rows, items, strict=True)
    ]


def ask_safely(rows):
    """If a batch fails, ask word by word; skip a word that still fails, for the next run."""
    try:
        return ask(rows)
    except ConnectionError:
        raise  # Ollama is off, no point in going on
    except Exception as e:
        if len(rows) == 1:
            print(f"  Skipped {rows[0][1]}: {str(e).splitlines()[0]}", flush=True)
            return []
        return [r for row in rows for r in ask_safely([row])]


def main(limit=None, dry_run=False):
    with review.get_conn() as conn:
        rows = conn.execute(
            """SELECT id, word, definition FROM voc_t
               WHERE NOT COALESCE(relations, '{}') ? 'synonyms'
               ORDER BY created_at DESC, id LIMIT %s""",
            (limit,),
        ).fetchall()
        conn.commit()
        done = 0
        for i in range(0, len(rows), BATCH):
            for wid, word, rel in ask_safely(rows[i : i + BATCH]):
                if dry_run:
                    print(
                        f"{word}\n   synonyms {rel['synonyms']}\n   antonyms {rel['antonyms']}"
                    )
                    continue
                done += conn.execute(
                    """UPDATE voc_t SET relations = COALESCE(relations, '{}') || %s::jsonb
                       WHERE id = %s AND NOT COALESCE(relations, '{}') ? 'synonyms'""",
                    (json.dumps(rel), wid),
                ).rowcount
            conn.commit()
            print(f"  {min(i + BATCH, len(rows))}/{len(rows)}", flush=True)
    if not dry_run:
        print(f"✓ Filled in {done} words, {len(rows) - done} left.")


def _selfcheck():
    assert clean("Big", ["large", "big", " huge ", "大", "large", ""], 4) == [
        "large",
        "huge",
    ]
    print("OK  fill_relations.clean")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        _selfcheck()
    elif "--try" in sys.argv:
        main(int(sys.argv[sys.argv.index("--try") + 1]), dry_run=True)
    else:
        main()
