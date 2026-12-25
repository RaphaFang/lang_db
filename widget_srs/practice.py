"""主動產出練習：一次給 10 個「語意相近」的字，你造句或寫成一段，$0 批改。

跟 run_review 的被動回想互補 —— 這裡是自己寫。用法：

  python3 -m widget_srs.practice [lang]
    1. 抓一個語意群集（種子字 + embedding 最近的 9 個）—— 相近才寫得成通順段落
    2. 秀出 10 個字 + 解釋
    3. 你選模式：s=每字造一句 / p=全部寫成一段
    4. 你把寫作打進去（空一行結束）
    5. 印出一段批改 prompt -> 貼到 Claude.ai / ChatGPT（網頁訂閱，$0）讀回饋

選字復用 embed 的 <=> 相似度；連線復用 review.get_conn。不寫 DB。
"""

import sys

from . import review

SYSTEM_GRADE = """You are an English writing teacher. Check the student's writing. Explain in Traditional Chinese (Taiwan usage); write corrected sentences in English.

Output these four parts in order, with the headings in English:
1. **Corrected text**: fix every mistake and keep the student's own sentences and meaning as far as possible.
2. **Mistakes**: list each one as "original → correction" with a one-sentence reason in Traditional Chinese. Cover spelling, grammar (tense, number, articles, prepositions), word choice and collocation, and punctuation. If there are none, write "No mistakes".
3. **Target words**: mark each word as "correct", "wrong" or "not used"; explain the wrong ones in Traditional Chinese.
4. **Overall**: a score (1-10) and one sentence in Traditional Chinese on what to improve first.

Point out real problems only; do not change things just to find fault. If something is correct but could sound more natural, mark it "suggestion". Start directly with part 1, without small talk, and do not write examples for unused words."""

MODES = {
    "s": "one separate sentence for each target word",
    "p": "one short, coherent English paragraph that uses every target word",
}


def pick_cluster(conn, n=10, lang=None):
    """種子字（優先今天要複習的，否則隨機）+ embedding 最近的 n-1 個。
    回傳 [(id, word, definition), ...]，種子在第一個。"""
    due = [c[0] for c in review.due_cards(conn, lang=lang)]
    with conn.cursor() as cur:
        # words due today first, then random; a word without a vector has no neighbours
        cur.execute(
            """SELECT id FROM voc_t
               WHERE embedding_qwen IS NOT NULL AND (%s::text IS NULL OR lang = %s)
               ORDER BY id = ANY(%s) DESC, random() LIMIT 1""",
            (lang, lang, due),
        )
        r = cur.fetchone()
    if not r:
        return []
    seed_id = r[0]

    # 同 embed.similar 的 <=> 查法，但這裡要 id（好抓解釋）且要含種子本身
    with conn.cursor() as cur:
        cur.execute(
            """SELECT v.id FROM voc_t v, voc_t me
               WHERE me.id = %s AND v.id != me.id AND v.embedding_qwen IS NOT NULL
               ORDER BY v.embedding_qwen <=> me.embedding_qwen
               LIMIT %s""",
            (seed_id, n - 1),
        )
        ids = [seed_id] + [r[0] for r in cur.fetchall()]
        cur.execute("SELECT id, word, definition FROM voc_t WHERE id = ANY(%s)", (ids,))
        by_id = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    return [(i, *by_id[i]) for i in ids if i in by_id]


def build_grade_prompt(cluster, mode, answer):
    listing = "\n".join(f"{i + 1}. {w} — {d}" for i, (_, w, d) in enumerate(cluster))
    return (
        SYSTEM_GRADE
        + f"\n\nTarget words ({len(cluster)}, similar in meaning):\n{listing}"
        + f"\n\nExercise: {MODES[mode]}"
        + f"\n\nStudent's writing:\n{answer}"
    )


def read_answer():
    print("\nStart writing (an empty line ends the input):")
    lines = []
    while True:
        try:
            ln = input()
        except EOFError:
            break
        if ln == "":
            break
        lines.append(ln)
    return "\n".join(lines).strip()


def main(lang=None):
    conn = review.get_conn()
    cluster = pick_cluster(conn, lang=lang)
    conn.close()
    if not cluster:
        print(
            "No word in voc_t has a vector yet. Run add_words or embed --backfill first."
        )
        return

    print(f"\n=== Practice these {len(cluster)} related words ===")
    for i, (_, w, d) in enumerate(cluster, 1):
        print(f"{i}. {w} — {d}")

    mode = ""
    while mode not in MODES:
        mode = (
            input("\nMode s=one sentence per word / p=one paragraph (q=quit): ")
            .strip()
            .lower()
        )
        if mode == "q":
            return

    answer = read_answer()
    if not answer:
        print("Nothing written, so nothing to grade.")
        return

    print("\n" + "=" * 60)
    print(
        "Copy everything below into Claude.ai / ChatGPT (web subscription) for feedback:"
    )
    print("=" * 60 + "\n")
    print(build_grade_prompt(cluster, mode, answer))


def _selfcheck():
    cluster = [
        (1, "disregard", "忽視"),
        (2, "overlook", "略過"),
        (3, "dismiss", "駁回"),
    ]
    p = build_grade_prompt(cluster, "p", "I disregard the rules.")
    assert "disregard" in p and "overlook" in p and "dismiss" in p
    assert MODES["p"] in p  # 模式說明有帶進去
    assert "I disregard the rules." in p  # 學生答案有帶進去
    assert build_grade_prompt(cluster, "s", "x").count(" — ") == 3  # 逐字列出
    print("OK  practice.build_grade_prompt")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else None)
