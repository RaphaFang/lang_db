"""補齊還沒標註近義／反義詞的舊字。

  python3 -m widget_srs.fill_relations --try 8   # 只印出結果，不寫入
  python3 -m widget_srs.fill_relations           # 補完全部，每批存一次，中斷可重跑

只處理 relations 裡沒有 synonyms 欄位的字。模型判斷「沒有」時會存成空陣列，
所以重跑不會再問一次，也不會覆蓋已經有的內容。
"""

import json
import sys

from pydantic import BaseModel

from . import llm, review

BATCH = 8

SYSTEM = """你是英文詞彙專家。使用者給你一批英文單字或片語，附上中文解釋。
請依照解釋裡的那個語意，為每一個標註：
- synonyms：2~4 個意思相近的英文詞或片語；沒有合適的就給空陣列
- antonyms：意思真正相反的英文詞，最多 3 個；沒有明確的反義詞就給空陣列，不要硬湊

規則：
- 只列真正存在、拼字正確的英文詞，純詞，不要解釋，不要中文
- 不要列出單字本身或它的詞形變化
- 詞性要和原字一致
- word 欄位照抄輸入的原字，即使它拼錯
- 依輸入順序輸出，數量與輸入完全相同"""


class Item(BaseModel):
    word: str
    synonyms: list[str]
    antonyms: list[str]


class Items(BaseModel):
    items: list[Item]


def clean(word, words, limit):
    """去掉空白、重複、原字本身和含中文的項目。"""
    out = []
    for w in (w.strip() for w in words):
        if w and w.isascii() and w.lower() != word.lower() and w not in out:
            out.append(w)
    return out[:limit]


def ask(rows):
    """[(id, word, definition), ...] -> [(id, word, {"synonyms", "antonyms"}), ...]"""
    prompt = "\n".join(f"{i}. {w}：{d}" for i, (_, w, d) in enumerate(rows, 1))
    items = llm.structured(SYSTEM, prompt, Items).items
    got, want = [x.word.strip().lower() for x in items], [r[1].lower() for r in rows]
    if got != want:
        raise ValueError(f"模型回的字對不上：{got} != {want}")
    return [
        (
            wid,
            word,
            {
                # 模型偶爾把同一個詞放兩邊，當反義詞的比較可信
                "synonyms": clean(
                    word, [s for s in x.synonyms if s not in x.antonyms], 4
                ),
                "antonyms": clean(word, x.antonyms, 3),
            },
        )
        for (wid, word, _), x in zip(rows, items, strict=True)
    ]


def ask_safely(rows):
    """整批失敗就拆成一個一個問；單字也失敗就跳過，留給下次重跑。"""
    try:
        return ask(rows)
    except ConnectionError:
        raise  # Ollama 沒開，繼續問也沒用
    except Exception as e:
        if len(rows) == 1:
            print(f"  跳過 {rows[0][1]}：{str(e).splitlines()[0]}", flush=True)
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
                        f"{word}\n   近義 {rel['synonyms']}\n   反義 {rel['antonyms']}"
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
        print(f"✓ 補了 {done} 個字，{len(rows) - done} 個沒補到。")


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
