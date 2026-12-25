"""Qwen 語意向量：voc_t 的「單字＋定義」轉成向量 + 相似詞現查。

核心觀念：一個字的向量只取決於「單字 + 定義 + 模型」，跟表裡有沒有別的字無關。
所以算一次就固定，不會因為新增別的字而要重算。要重算的情況只有兩種：
改了定義，或換掉 MODEL（等於換座標系）—— 把 embedding_qwen 清成 NULL 再跑 backfill()。
相似詞不預存，用 similar() 對當下整張表現查，永遠最新。

  python3 -m widget_srs.embed --backfill    # 補算所有還沒有向量的字
"""

import math
import os

MODEL = os.environ.get("LANG_EMBED_MODEL", "qwen3-embedding:8b-fp16")
DIM = 1024  # 模型原生 4096 維；Qwen3 支援截短，1024 維才能用 pgvector 的索引
BATCH = 20


def _text(word, definition) -> str:
    """加上定義才準：只給單字時，模型常被拼字相似度帶偏。"""
    return f"{word}: {definition}" if definition else word


def _shorten(vec) -> list[float]:
    """截到 DIM 維，再重新正規化成單位長度。"""
    v = vec[:DIM]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def embed_cards(cards) -> list[list[float]]:
    """[(word, definition), ...] -> 每張卡一個 1024 維向量。"""
    import ollama

    resp = ollama.embed(model=MODEL, input=[_text(w, d) for w, d in cards])
    return [_shorten(v) for v in resp["embeddings"]]


def _vec_literal(vec) -> str:
    """轉成 pgvector 文字字面值 '[a,b,c]'，配 %s::vector 使用（免裝 pgvector-python）。"""
    return "[" + ",".join(map(str, vec)) + "]"


def similar(conn, word_id, k=5):
    """跟 word_id 最近的 k 個字，餘弦距離，對當下整張表現查。回傳 [(word, lang), ...]。"""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT v.word, v.lang
               FROM voc_t v, voc_t me
               WHERE me.id = %s AND me.embedding_qwen IS NOT NULL
                 AND v.id != me.id AND v.embedding_qwen IS NOT NULL
               ORDER BY v.embedding_qwen <=> me.embedding_qwen
               LIMIT %s""",
            (word_id, k),
        )
        return cur.fetchall()


def missing(conn) -> list[tuple]:
    """還沒有向量的字：[(id, word), ...]"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, word FROM voc_t WHERE embedding_qwen IS NULL ORDER BY created_at, word"
        )
        return cur.fetchall()


def backfill(conn, on_progress=None):
    """補算還沒有向量的 row。每批各自 commit，中斷後重跑會從剩下的接著算。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, word, definition FROM voc_t WHERE embedding_qwen IS NULL"
        )
        rows = cur.fetchall()
    conn.commit()  # 算向量很久，先結束讀取的 transaction
    for i in range(0, len(rows), BATCH):
        chunk = rows[i : i + BATCH]
        vecs = embed_cards([(w, d) for _, w, d in chunk])
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE voc_t SET embedding_qwen = %s::vector WHERE id = %s",
                [(_vec_literal(v), r[0]) for v, r in zip(vecs, chunk, strict=True)],
            )
        conn.commit()
        if on_progress:
            on_progress(i + len(chunk), len(rows))
    return len(rows)


def _selfcheck():
    # 純函式，不需模型/DB
    assert _vec_literal([0.5, -1.0, 2.0]) == "[0.5,-1.0,2.0]"
    assert _text("cat", "貓") == "cat: 貓" and _text("cat", None) == "cat"
    v = _shorten([3.0, 4.0] + [0.0] * 4094)
    assert len(v) == DIM and v[:2] == [0.6, 0.8]
    print("OK  embed helpers")


if __name__ == "__main__":
    import sys

    if "--backfill" in sys.argv:
        from . import review

        with review.get_conn() as c:
            n = backfill(c, lambda a, b: print(f"  {a}/{b}", flush=True))
        print(f"✓ 補算 {n} 個字的向量。")
    else:
        _selfcheck()
