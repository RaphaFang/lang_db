"""Qwen semantic vectors: "word + definition" in voc_t -> vector, plus live similarity search.

A vector depends only on the word, its definition and the model, never on other rows, so it
is computed once. It needs recomputing only when the definition or MODEL changes (a new
model is a new coordinate system): set embedding_qwen to NULL and run backfill().
Similar words are not stored; similar() queries the whole table live, so it is always current.

  python3 -m widget_srs.embed --backfill    # compute every missing vector
"""

import math
import os

MODEL = os.environ.get("LANG_EMBED_MODEL", "qwen3-embedding:8b-fp16")
DIM = 1024  # native size is 4096; Qwen3 can be shortened, and pgvector indexes need <= 2000
BATCH = 20


def _text(word, definition) -> str:
    """The definition matters: with the word alone, the model leans on similar spelling."""
    return f"{word}: {definition}" if definition else word


def _shorten(vec) -> list[float]:
    """Cut to DIM dimensions, then normalize back to unit length."""
    v = vec[:DIM]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def embed_cards(cards) -> list[list[float]]:
    """[(word, definition), ...] -> one 1024-dimension vector per card."""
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
    """Words without a vector: [(id, word), ...]"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, word FROM voc_t WHERE embedding_qwen IS NULL ORDER BY created_at, word"
        )
        return cur.fetchall()


def backfill(conn, on_progress=None):
    """Compute missing vectors. Commits per batch, so a rerun continues where it stopped."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, word, definition FROM voc_t WHERE embedding_qwen IS NULL"
        )
        rows = cur.fetchall()
    conn.commit()  # embedding is slow; end the read transaction first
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
    # pure functions, no model or DB needed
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
        print(f"✓ Computed vectors for {n} words.")
    else:
        _selfcheck()
