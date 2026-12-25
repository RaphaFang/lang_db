"""Material written by the model: word comparisons and short readings.

Results are saved in data/, so they open at once next time.
"""

import re

from pydantic import BaseModel

from . import drill, embed, llm, models, store

BLANK = "____"


class WordNote(BaseModel):
    word: str
    core: str
    usage: str
    example: str


class ClozeQuestion(BaseModel):
    sentence: str
    answer: str
    reason: str


class Comparison(BaseModel):
    summary: str
    words: list[WordNote]
    questions: list[ClozeQuestion]


class ChoiceQuestion(BaseModel):
    question: str
    options: list[str]
    answer: str
    reason: str


class Paragraph(BaseModel):
    english: str
    chinese: str


class Reading(BaseModel):
    title: str
    paragraphs: list[Paragraph]
    questions: list[ChoiceQuestion]


COMPARE = f"""You are an English teacher. The student cannot tell apart a set of words with similar meanings.
Write every explanation in Traditional Chinese (Taiwan usage) and every example in English.

- summary: 2-3 sentences in Traditional Chinese on the key difference within the set.
- words: one entry per word; copy "word" exactly as given.
  - core: one sentence in Traditional Chinese on the meaning only this word has, so it stands apart from the others.
  - usage: in Traditional Chinese, its tone, formality and common collocations (list 2-3 collocations in English).
  - example: one natural English sentence where the other words of the set would be wrong or sound odd.
- questions: one fill-in-the-blank question per word, in shuffled order.
  - sentence: an English sentence with {BLANK} where the answer goes. The answer must not appear in the sentence.
    Give enough context that only one word fits best, and make the blank take the base form of the word.
    Use everyday or work situations. Do not test grammar terms.
  - answer: copied exactly from "words".
  - reason: in Traditional Chinese, why it is this word and not the others."""

READING = """You write graded readers in English. Write a short text with the given target words for a student who is learning them.

- About {length} English words in 3 paragraphs. It must be coherent, with a concrete plot or point of view, not a string of vocabulary.
- Pick 5-6 target words that fit naturally into one story. You may inflect them; use them in a typical way.
  Leave out the ones that do not fit. Do not force them in.
- Keep all other vocabulary at B1-B2, so the student can guess the target words from context.
- title: an English title.
- paragraphs: "english" is the original text; "chinese" is a fluent Traditional Chinese (Taiwan usage) translation with no English mixed in.
- questions: 3 multiple-choice reading comprehension questions in English with 4 options each. "answer" copies the full text of the correct option.
  "reason" explains it in Traditional Chinese and points to the place in the text."""


def _ask(system, prompt, schema):
    if not llm.is_claude():
        models.release(embed.MODEL)
    return llm.structured(system, prompt, schema)


def _listing(words):
    return "\n".join(f"- {w}: {d}" for w, d in words)


def clean_comparison(result, words):
    """Drop broken questions: no blank, answer not in the set, or answer given away."""
    known = {w.lower(): w for w in words}
    good = []
    for q in result.questions:
        q.sentence = re.sub(r"_{2,}", BLANK, q.sentence)
        answer = known.get(q.answer.strip().lower())
        if (
            answer
            and q.sentence.count(BLANK) == 1
            and not drill.pattern(answer).search(q.sentence)
        ):
            q.answer = answer
            good.append(q)
    result.questions = good
    return result


def clean_reading(result):
    result.questions = [
        q
        for q in result.questions
        if q.answer in q.options and len(set(q.options)) == len(q.options) >= 2
    ]
    return result


def compare(words) -> str:
    """words: [(word, definition), ...]. Returns the id of the saved entry."""
    names = [w for w, _ in words]
    result = _ask(COMPARE, "Compare these words:\n" + _listing(words), Comparison)
    result = clean_comparison(result, names)
    return store.add("comparisons", {"group": names, **result.model_dump()})


def write_reading(words, topic, length=180) -> str:
    result = _ask(
        READING.format(length=length),
        f"Topic: {topic}\n\nTarget words:\n{_listing(words)}",
        Reading,
    )
    return store.add(
        "readings",
        {
            "topic": topic,
            "targets": [w for w, _ in words],
            **clean_reading(result).model_dump(),
        },
    )


def confusable(conn, limit=40):
    """Words that are easy to mix up: close vectors, different roots, 2 to 4 per set."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT a.word, b.word
               FROM voc_t a JOIN voc_t b ON a.id < b.id AND a.lang = b.lang
               WHERE a.word ~ '^[A-Za-z-]+$' AND b.word ~ '^[A-Za-z-]+$'
                 AND a.embedding_qwen <=> b.embedding_qwen < 0.28
                 AND left(lower(a.word), 4) <> left(lower(b.word), 4)
                 AND right(lower(a.word), 6) <> right(lower(b.word), 6)
               ORDER BY a.embedding_qwen <=> b.embedding_qwen"""
        )
        pairs = cur.fetchall()
    near = {}
    for a, b in pairs:
        near.setdefault(a, []).append(b)
        near.setdefault(b, []).append(a)
    groups, used = [], set()
    for a, b in pairs:
        if a in used or b in used:
            continue
        group = [a, b]
        # only words close to both of the first two, so the whole set is confusable
        group += [w for w in near[a] if w in near[b] and w not in used][:2]
        used.update(group)
        groups.append(group)
    return groups[:limit]


if __name__ == "__main__":
    note = {"core": "", "usage": "", "example": ""}
    c = Comparison(
        summary="",
        words=[{"word": "confine", **note}],
        questions=[
            {"sentence": "They ___ him.", "answer": "Confine", "reason": ""},
            {"sentence": "No blank here.", "answer": "confine", "reason": ""},
            {"sentence": "He confined, ____ it.", "answer": "confine", "reason": ""},
            {"sentence": "A ____ B.", "answer": "other", "reason": ""},
        ],
    )
    got = clean_comparison(c, ["confine"]).questions
    assert [(q.sentence, q.answer) for q in got] == [("They ____ him.", "confine")]
    q = {"question": "?", "reason": ""}
    r = Reading(
        title="",
        paragraphs=[],
        questions=[
            {"options": ["a", "b"], "answer": "a", **q},
            {"options": ["a", "b"], "answer": "c", **q},
        ],
    )
    assert len(clean_reading(r).questions) == 1
    print("OK  coach")
