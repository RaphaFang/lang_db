"""請模型寫的教材：易混字辨析、用今天的字寫短文。寫好就存進 data/，之後看不用再等。"""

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


COMPARE = f"""你是英文老師，學生分不清一組意思相近的單字。用繁體中文講解，例句用英文。

- summary：2~3 句，點出這組字最關鍵的差別。
- words：每個單字一筆，word 照抄輸入的寫法。
  - core：一句話講它獨有的核心意思，要能跟其他字區分開。
  - usage：語氣、正式程度、常見搭配（列 2~3 個英文搭配）。
  - example：一句自然的英文例句，換成同組其他字會不對或不自然。
- questions：每個單字各出一題選字填空，順序打散。
  - sentence：英文句子，答案的位置寫成 {BLANK}，句子裡不能出現答案。
    上下文線索要足夠明確，只有一個字最合適；空格要能直接填入單字原形。
    用日常或工作情境出題，不要考文法術語。
  - answer：照抄 words 裡的寫法。
  - reason：為什麼是這個字，而不是另外幾個。"""

READING = """你是英文分級讀物作者。用指定的目標單字寫一篇短文，給正在背這些單字的學生讀。

- 長度約 {length} 個英文字，分 3 段；內容要連貫、有具體情節或觀點，不能只是把單字串起來。
- 從目標單字裡挑 5~6 個能自然放進同一個故事的來用，可以依文法變化詞形，用法要典型。
  放不進去的就不用，不要硬塞。
- 目標單字以外的用字維持在 B1~B2，讓學生能靠上下文猜出目標單字的意思。
- title：英文標題。
- paragraphs：每段的 english 是原文，chinese 是通順的繁體中文翻譯，不夾雜英文。
- questions：3 題英文閱讀理解選擇題，每題 4 個選項；answer 照抄正確選項的完整文字；
  reason 用繁體中文說明，並指出根據文章哪裡。"""


def _ask(system, prompt, schema):
    if not llm.is_claude():
        models.release(embed.MODEL)
    return llm.structured(system, prompt, schema)


def _listing(words):
    return "\n".join(f"- {w}：{d}" for w, d in words)


def clean_comparison(result, words):
    """丟掉壞掉的題目：沒有空格、答案不在這組字裡、或句子洩漏答案。"""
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
    """words：[(word, definition), ...]。回傳存檔的 id。"""
    names = [w for w, _ in words]
    result = _ask(COMPARE, "請辨析這組單字：\n" + _listing(words), Comparison)
    result = clean_comparison(result, names)
    return store.add("comparisons", {"group": names, **result.model_dump()})


def write_reading(words, topic, length=180) -> str:
    result = _ask(
        READING.format(length=length),
        f"主題：{topic}\n\n目標單字：\n{_listing(words)}",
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
    """字庫裡最容易混淆的字：向量很近、又不是同一個字根的單字，每組 3~4 個。"""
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
        # 只收跟前兩個字都近的，整組才真的互相容易混淆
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
