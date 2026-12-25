"""Fill in the blank and dictation: pick questions, check answers, count results. No model.

A right answer adds 1 to writing_count (fill in the blank) or listening_count (dictation)
in learning_t. A miss adds 1 to failure_count and moves the next review up to tomorrow,
unless it is due sooner. Only the date changes, never FSRS difficulty or stability, and
nothing goes into review_log_t: practice is not a review rating and would pollute the data
the scheduler is trained on. Words never reviewed have no learning_t row and are not counted.
"""

import difflib
import re

CLOZE, DICTATION = "writing_count", "listening_count"
_TAIL = r"(?:s|es|ed|d|ing|er|ers|ly|'s)?"


def _forms(token):
    """Common forms of a word: confine -> confined, confining, ... (no irregular forms)."""
    forms = [re.escape(token) + _TAIL]
    if token[-1] in "eE":
        forms.append(re.escape(token[:-1]) + "(?:ing|ed|er|ers)")
    if token[-1] in "yY":
        forms.append(re.escape(token[:-1]) + "(?:ies|ied|ier|iest|ily)")
    forms.append(re.escape(token + token[-1]) + "(?:ing|ed|er|ers)")
    return "(?:" + "|".join(forms) + ")"


def pattern(word):
    """Find the word or phrase in a sentence; mainly the first word of a phrase inflects."""
    tokens = word.replace("’", "'").split()
    parts = [_forms(tokens[0])] + [re.escape(t) for t in tokens[1:]]
    if len(tokens) > 1:
        parts[-1] += _TAIL
    body = r"\s+".join(parts).replace("'", "['’]")
    return re.compile(rf"(?<![\w-])(?:{body})(?![\w-])", re.IGNORECASE)


def blank(word, sentences):
    """(before, answer, after), or None if no example contains the word."""
    for s in sentences or []:
        m = pattern(word).search(s)
        if m:
            return s[: m.start()], m.group(), s[m.end() :]
    return None


def mask(word, text):
    """Hide the answer where it appears in the definition."""
    return pattern(word).sub("___", text or "")


def _norm(text):
    return re.sub(r"\s+", " ", text.replace("’", "'")).strip().lower()


def check(typed, answer, word):
    """'right', 'form' (right word, wrong form) or 'wrong'."""
    if _norm(typed) == _norm(answer):
        return "right"
    return "form" if pattern(word).fullmatch(typed.strip()) else "wrong"


def _words(text):
    return re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", _norm(text))


def compare(typed, target):
    """Word-by-word check: [(target word, correct?), ...], ignoring case and punctuation."""
    want = _words(target)
    good = set()
    matcher = difflib.SequenceMatcher(a=want, b=_words(typed), autojunk=False)
    for block in matcher.get_matching_blocks():
        good.update(range(block.a, block.a + block.size))
    return [(w, i in good) for i, w in enumerate(want)]


def heard(typed, cut):
    """In sentence dictation: was the studied word right? Other mistakes do not count."""
    before, answer, _ = cut
    start = len(_words(before))
    flags = compare(typed, "".join(cut))[start : start + len(_words(answer))]
    return all(ok for _, ok in flags)


def pick(conn, column, n=10, learned_only=True):
    """Words for a round: least practiced in this exercise first, random within a tie."""
    assert column in (CLOZE, DICTATION)
    join = "JOIN" if learned_only else "LEFT JOIN"
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT v.id, v.word, v.pronunciation, v.definition, v.sentences
                FROM voc_t v {join} learning_t l ON l.word_id = v.id
                WHERE v.lang = 'en'
                ORDER BY coalesce(l.{column}, 0), random()"""
        )
        items = []
        for word_id, word, ipa, definition, sentences in cur:
            cut = blank(word, sentences)
            if cut:
                items.append(
                    {
                        "id": word_id,
                        "word": word,
                        "ipa": ipa or "",
                        "definition": definition or "",
                        "cut": cut,
                        "sentence": "".join(cut),
                    }
                )
            if len(items) == n:
                break
    return items


def record(conn, word_id, column, ok) -> bool:
    """Record one answer. True if a miss moved the review date up."""
    assert column in (CLOZE, DICTATION, "reading_count")
    target = column if ok else "failure_count"
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE learning_t SET {target} = coalesce({target}, 0) + 1 WHERE word_id = %s",
            (word_id,),
        )
        if not ok:
            cur.execute(
                """UPDATE learning_t SET next_review_date = CURRENT_DATE + 1
                   WHERE word_id = %s AND next_review_date > CURRENT_DATE + 1""",
                (word_id,),
            )
        sooner = not ok and cur.rowcount == 1
    conn.commit()
    return sooner


if __name__ == "__main__":
    assert blank("confine", ["He was confined to bed."]) == (
        "He was ",
        "confined",
        " to bed.",
    )
    assert blank("stumble upon", ["We stumbled upon it."])[1] == "stumbled upon"
    assert blank("pity", ["She pitied him."])[1] == "pitied"
    assert blank("commit", ["He is committing it."])[1] == "committing"
    assert blank("art", ["An article."]) is None
    assert blank("don’t worry", ["Don't worry, dear."])[1] == "Don't worry"
    assert mask("confine", "confine 強調限制") == "___ 強調限制"
    assert check("Confined ", "confined", "confine") == "right"
    assert check("confine", "confined", "confine") == "form"
    assert check("confide", "confined", "confine") == "wrong"
    got = compare("the cat sit on mat", "The cat sat on the mat.")
    assert [w for w, ok in got if not ok] == ["sat", "the"], got
    cut = ("The quiet design has ", "appeal", " for people.")
    assert heard(
        "the quite design has appeal", cut
    )  # another word is wrong, "appeal" was heard
    assert not heard("the quiet design has a peel for people", cut)
    print("OK  drill")
