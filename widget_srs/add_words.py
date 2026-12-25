"""Import new vocabulary via the local Qwen model, straight into voc_t.

Workflow (the words.txt inbox):
  1. jot new words in words.txt, one per line (blank lines / #comments ignored)
  2. run:  python3 -m widget_srs.add_words
     -> skips words already in voc_t
     -> asks the model for definition + 2 example sentences per word
     -> inserts into voc_t (ON CONFLICT (word,lang) DO NOTHING), then embeds them
     -> on full success, clears words.txt

The web UI (app.py) does the same with an edit step in between.
Model: see llm.py (LANG_LLM_MODEL, default local qwen3.8:27b).
"""

import os
import json

from pydantic import BaseModel
from . import embed, llm, review

WORDS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "words.txt")
LANG = (
    "en"  # ponytail: single language; add a per-line "word\tlang" tag if you add more
)

SYSTEM = """你是英文單字學習助手。使用者會給你一批英文單字或片語，你要為每一個產出學習卡片。

每張卡片欄位：
- word：更正拼字後的標準英文形式（若輸入有錯字，用正確拼法）
- pronunciation：英文 IPA 音標，例如 /dɪsˈkɑːd/
- definition：用繁體中文解釋語意、細微差異與典型用法，2~4 句；只解釋單字本身，不要提拼字更正
- daily_sentence：一句偏「日常生活」的英文例句
- academic_sentence：一句偏「專業／學術」的英文例句
- synonyms：2~4 個同語言、意思相近的詞（純詞，不要解釋）
- antonyms：意思真正相反的詞；沒有明確的反義詞就給空陣列 []，不要硬湊

例句要求：
- 難度中高、實用。不要太簡單（避免 "I have a cat." 這種），也不要艱澀到日常與學術都用不到。
- 每句自然、完整，能示範這個詞的典型用法。

務必依輸入順序輸出，且卡片數量與輸入單字數量完全相同。"""


class Card(BaseModel):
    word: str
    pronunciation: str = ""
    definition: str
    daily_sentence: str
    academic_sentence: str
    synonyms: list[str] = []
    antonyms: list[str] = []


class Batch(BaseModel):
    cards: list[Card]


def read_words(path=WORDS_FILE):
    """Non-empty, non-comment lines from the inbox."""
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [
            ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")
        ]


def existing_words(conn, words):
    """Subset of `words` (case-insensitive) already in voc_t."""
    if not words:
        return set()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT lower(word) FROM voc_t WHERE lang = %s AND lower(word) = ANY(%s)",
            (LANG, [w.lower() for w in words]),
        )
        return {r[0] for r in cur.fetchall()}


def generate(words):
    """One card per word, from the model in llm.py. Returns list[Card] (same order/count)."""
    prompt = "為以下單字各產生一張卡片：\n" + "\n".join(
        f"{i + 1}. {w}" for i, w in enumerate(words)
    )
    return llm.structured(SYSTEM, prompt, Batch).cards


def insert(conn, cards):
    """Write cards only; embedding_qwen stays NULL until embed.backfill() fills it."""
    rows = [
        (
            c.word.lower(),
            c.pronunciation,
            LANG,
            1,
            c.definition,
            json.dumps([c.daily_sentence, c.academic_sentence]),
            json.dumps({"synonyms": c.synonyms, "antonyms": c.antonyms}),
        )
        for c in cards
    ]
    sql = """INSERT INTO voc_t (word, pronunciation, lang, mastery_level, definition, sentences, relations)
             VALUES (%s, %s, %s, %s, %s, %s, %s)
             ON CONFLICT (word, lang) DO NOTHING"""
    with conn.cursor() as cur:
        cur.executemany(sql, rows)
        inserted = cur.rowcount
    conn.commit()
    return inserted


def main():
    words = read_words()
    if not words:
        print(f"words.txt is empty ({WORDS_FILE}). Add a few words and run again.")
        return

    conn = review.get_conn()
    known = existing_words(conn, words)
    todo = [w for w in words if w.lower() not in known]
    if known:
        print(f"Skipped {len(known)} words already in voc_t.")
    if not todo:
        print("No new words. Clearing words.txt.")
        open(WORDS_FILE, "w").close()
        conn.close()
        return

    print(f"Writing cards for {len(todo)} new words with {llm.MODEL}…")
    cards = generate(todo)
    if len(cards) != len(todo):
        print(
            f"⚠️ The model returned {len(cards)} cards for {len(todo)} words. "
            f"Nothing was saved and words.txt is unchanged. Please run again."
        )
        conn.close()
        return

    inserted = insert(conn, cards)
    embed.backfill(conn)
    conn.close()
    # ponytail: all-or-nothing — full batch succeeded, so the inbox is drained.
    open(WORDS_FILE, "w").close()
    print(
        f"✓ Saved {inserted} words to voc_t ({len(cards) - inserted} skipped as duplicates). words.txt is now empty."
    )


def _selfcheck():
    # read_words parsing (no API / DB needed)
    import tempfile

    p = tempfile.mktemp()
    with open(p, "w") as f:
        f.write("# a comment\n\ndisregard\n  overlook  \n\n# skip me\npivot\n")
    assert read_words(p) == ["disregard", "overlook", "pivot"], read_words(p)
    # schema round-trips
    b = Batch(
        cards=[
            Card(
                word="x",
                pronunciation="/x/",
                definition="d",
                daily_sentence="a",
                academic_sentence="b",
            )
        ]
    )
    assert b.cards[0].word == "x"
    os.remove(p)
    print("OK  add_words helpers (read_words + schema).")


if __name__ == "__main__":
    import sys

    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        main()
