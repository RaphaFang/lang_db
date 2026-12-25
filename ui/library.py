"""字庫：搜尋、修改、刪除已經存進去的字。"""

import json

import pandas as pd
import psycopg
import streamlit as st

from ui.drills import play
from ui.waiting import md
from widget_srs import embed, review, speech

FILTERS = {
    "全部": "TRUE",
    "還沒學": "l.word_id IS NULL",
    "學過": "l.word_id IS NOT NULL",
    "到期": "l.next_review_date <= CURRENT_DATE",
}


def _split(text):
    return [s.strip() for s in text.replace("、", ",").split(",") if s.strip()]


def search(conn, text, which):
    like = (
        "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    )
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT v.id, v.word, v.definition, l.next_review_date, v.created_at::date
                FROM voc_t v LEFT JOIN learning_t l ON l.word_id = v.id
                WHERE ({FILTERS[which]}) AND (v.word ILIKE %s OR v.definition ILIKE %s)
                ORDER BY v.word ILIKE %s DESC, v.created_at DESC, lower(v.word)""",
            (like, like, like),
        )
        return cur.fetchall()


def update(conn, word_id, f):
    """存回去；單字或解釋改了，舊向量就不準，清掉等「計算向量」重算。"""
    with conn.cursor() as cur:
        cur.execute(
            """UPDATE voc_t SET
                 embedding_qwen = CASE WHEN word = %(word)s
                   AND definition IS NOT DISTINCT FROM %(definition)s
                   THEN embedding_qwen END,
                 word = %(word)s, pronunciation = %(pronunciation)s,
                 definition = %(definition)s, sentences = %(sentences)s,
                 relations = coalesce(relations, '{}') || %(relations)s
               WHERE id = %(id)s RETURNING embedding_qwen IS NULL""",
            {**f, "id": word_id},
        )
        cleared = cur.fetchone()[0]
    conn.commit()
    return cleared


def _save(word_id):
    get = lambda k: st.session_state[f"lib-{word_id}-{k}"].strip()  # noqa: E731
    if not get("word"):
        st.toast("單字不能空白。", icon=":material/error:")
        return
    fields = {
        "word": get("word"),
        "pronunciation": get("pronunciation"),
        "definition": get("definition"),
        "sentences": json.dumps(
            [s.strip() for s in get("sentences").splitlines() if s.strip()]
        ),
        "relations": json.dumps(
            {"synonyms": _split(get("synonyms")), "antonyms": _split(get("antonyms"))}
        ),
    }
    try:
        with review.get_conn() as conn:
            cleared = update(conn, word_id, fields)
    except psycopg.errors.UniqueViolation:
        st.toast(f"「{fields['word']}」已經在字庫裡。", icon=":material/error:")
        return
    st.toast(
        "已儲存。到「加字」按「計算向量」更新它的向量。" if cleared else "已儲存。",
        icon=":material/check:",
    )


def _delete(word_id, word):
    with review.get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM voc_t WHERE id = %s", (word_id,))
    # 換一個 key 讓表格取消選取，不然會自動選到下一個字，連點就誤刪
    st.session_state.lib_round = st.session_state.get("lib_round", 0) + 1
    st.toast(f"已刪除「{word}」")


def _editor(conn, word_id):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT word, pronunciation, definition, sentences, relations,
                      (SELECT count(*) FROM review_log_t WHERE word_id = v.id)
               FROM voc_t v WHERE id = %s""",
            (word_id,),
        )
        word, ipa, definition, sentences, relations, reviews = cur.fetchone()
    relations = relations or {}
    key = lambda k: f"lib-{word_id}-{k}"  # noqa: E731

    st.subheader(md(word), anchor=False)
    near = [w for w, _ in embed.similar(conn, word_id)]
    if near:
        st.caption("語意相近：" + "、".join(md(w) for w in near))
    if speech.available() and st.button("聽發音", icon=":material/volume_up:"):
        play(word)
    with st.form(f"lib-{word_id}", enter_to_submit=False):
        left, right = st.columns(2)
        left.text_input("單字", word, key=key("word"))
        right.text_input("音標", ipa or "", key=key("pronunciation"))
        st.text_area("解釋", definition or "", key=key("definition"))
        st.text_area("例句，一行一句", "\n".join(sentences or []), key=key("sentences"))
        left, right = st.columns(2)
        left.text_input(
            "近義詞", ", ".join(relations.get("synonyms") or []), key=key("synonyms")
        )
        right.text_input(
            "反義詞", ", ".join(relations.get("antonyms") or []), key=key("antonyms")
        )
        st.form_submit_button("儲存", type="primary", on_click=_save, args=(word_id,))
    with st.popover("刪除這個字"):
        history = f"和 {reviews} 筆複習紀錄" if reviews else ""
        st.write(f"會永久刪除「{md(word)}」{history}，不能復原。")
        st.button("確定刪除", on_click=_delete, args=(word_id, word))


def page():
    st.title("字庫")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        text = st.text_input("搜尋單字或解釋", placeholder="例如 confine 或 限制")
        which = st.segmented_control(
            "顯示", list(FILTERS), default="全部", required=True
        )
    with review.get_conn() as conn:
        rows = search(conn, text.strip(), which)
        st.caption(f"{len(rows)} 個字，點左邊的方框可以修改。")
        if not rows:
            return
        table = pd.DataFrame(
            [
                (w, d, "還沒學" if due is None else due.isoformat(), at)
                for _, w, d, due, at in rows
            ],
            columns=["單字", "解釋", "下次複習", "加入日期"],
        )
        picked = st.dataframe(
            table,
            key=f"lib-table-{which}-{text}-{st.session_state.get('lib_round', 0)}",
            hide_index=True,
            height=360,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "單字": st.column_config.TextColumn(width="small"),
                "解釋": st.column_config.TextColumn(width="large"),
            },
        ).selection.rows
        if picked and picked[0] < len(rows):
            _editor(conn, rows[picked[0]][0])


if __name__ == "__main__":
    assert _split("a, b、c,,") == ["a", "b", "c"]
    print("OK  library")
