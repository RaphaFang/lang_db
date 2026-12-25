"""填空與聽寫：出題、比對答案、記錄次數。不需要模型。

答對時把 learning_t 的 writing_count（填空）或 listening_count（聽寫）加 1，
答錯加 failure_count，並把下次複習提前到明天（本來就更早的不動）。
只改日期，不改 FSRS 的難度和穩定度，也不寫 review_log_t：練習不是一次複習評分，
混進去會弄髒訓練排程用的資料。還沒複習過的字沒有 learning_t，不記錄。
"""

import difflib
import re

CLOZE, DICTATION = "writing_count", "listening_count"
_TAIL = r"(?:s|es|ed|d|ing|er|ers|ly|'s)?"


def _forms(token):
    """一個英文字的常見變化：confine -> confined、confining…（不含不規則變化）"""
    forms = [re.escape(token) + _TAIL]
    if token[-1] in "eE":
        forms.append(re.escape(token[:-1]) + "(?:ing|ed|er|ers)")
    if token[-1] in "yY":
        forms.append(re.escape(token[:-1]) + "(?:ies|ied|ier|iest|ily)")
    forms.append(re.escape(token + token[-1]) + "(?:ing|ed|er|ers)")
    return "(?:" + "|".join(forms) + ")"


def pattern(word):
    """在句子裡找這個字或片語；片語只有第一個字會變化（stumbled upon）。"""
    tokens = word.replace("’", "'").split()
    parts = [_forms(tokens[0])] + [re.escape(t) for t in tokens[1:]]
    if len(tokens) > 1:
        parts[-1] += _TAIL
    body = r"\s+".join(parts).replace("'", "['’]")
    return re.compile(rf"(?<![\w-])(?:{body})(?![\w-])", re.IGNORECASE)


def blank(word, sentences):
    """(前文, 答案, 後文)；例句裡找不到這個字就回傳 None。"""
    for s in sentences or []:
        m = pattern(word).search(s)
        if m:
            return s[: m.start()], m.group(), s[m.end() :]
    return None


def mask(word, text):
    """把解釋裡出現的答案遮起來。"""
    return pattern(word).sub("＿＿＿", text or "")


def _norm(text):
    return re.sub(r"\s+", " ", text.replace("’", "'")).strip().lower()


def check(typed, answer, word):
    """'right'、'form'（字對了但詞形不對）或 'wrong'"""
    if _norm(typed) == _norm(answer):
        return "right"
    return "form" if pattern(word).fullmatch(typed.strip()) else "wrong"


def _words(text):
    return re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", _norm(text))


def compare(typed, target):
    """聽寫逐字比對：[(目標的字, 有沒有寫對), ...]，忽略大小寫與標點。"""
    want = _words(target)
    good = set()
    matcher = difflib.SequenceMatcher(a=want, b=_words(typed), autojunk=False)
    for block in matcher.get_matching_blocks():
        good.update(range(block.a, block.a + block.size))
    return [(w, i in good) for i, w in enumerate(want)]


def heard(typed, cut):
    """整句聽寫時，要練的那個字有沒有寫對；句子其他地方寫錯不算它的錯。"""
    before, answer, _ = cut
    start = len(_words(before))
    flags = compare(typed, "".join(cut))[start : start + len(_words(answer))]
    return all(ok for _, ok in flags)


def pick(conn, column, n=10, learned_only=True):
    """出題用的字：這項練習做得最少的優先，同次數隨機。"""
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
    """記一次練習。答錯而且複習日因此提前時回傳 True。"""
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
    assert mask("confine", "confine 強調限制") == "＿＿＿ 強調限制"
    assert check("Confined ", "confined", "confine") == "right"
    assert check("confine", "confined", "confine") == "form"
    assert check("confide", "confined", "confine") == "wrong"
    got = compare("the cat sit on mat", "The cat sat on the mat.")
    assert [w for w, ok in got if not ok] == ["sat", "the"], got
    cut = ("The quiet design has ", "appeal", " for people.")
    assert heard("the quite design has appeal", cut)  # 別的字寫錯，appeal 有聽出來
    assert not heard("the quiet design has a peel for people", cut)
    print("OK  drill")
