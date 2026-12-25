"""Library: search, edit and delete saved words."""

import json

import pandas as pd
import psycopg
import streamlit as st

from ui.drills import play
from ui.waiting import count, md
from widget_srs import embed, review, speech

FILTERS = {
    "All": "TRUE",
    "Not learned": "l.word_id IS NULL",
    "Learned": "l.word_id IS NOT NULL",
    "Due": "l.next_review_date <= CURRENT_DATE",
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
    """Save. A changed word or definition makes the vector stale, so clear it until
    Compute vectors runs again."""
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
        st.toast("The word cannot be empty.", icon=":material/error:")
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
        st.toast(
            f"“{fields['word']}” is already in the library.", icon=":material/error:"
        )
        return
    st.toast(
        "Saved. Press Compute vectors in Add words to update its vector."
        if cleared
        else "Saved.",
        icon=":material/check:",
    )


def _delete(word_id, word):
    with review.get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM voc_t WHERE id = %s", (word_id,))
    # a new key clears the selection; otherwise the next word gets selected and a
    # double click would delete it too
    st.session_state.lib_round = st.session_state.get("lib_round", 0) + 1
    st.toast(f"Deleted “{word}”")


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
        st.caption("Similar: " + ", ".join(md(w) for w in near))
    if speech.available() and st.button("Listen", icon=":material/volume_up:"):
        play(word)
    with st.form(f"lib-{word_id}", enter_to_submit=False):
        left, right = st.columns(2)
        left.text_input("Word", word, key=key("word"))
        right.text_input("Pronunciation", ipa or "", key=key("pronunciation"))
        st.text_area("Definition", definition or "", key=key("definition"))
        st.text_area(
            "Examples, one per line", "\n".join(sentences or []), key=key("sentences")
        )
        left, right = st.columns(2)
        left.text_input(
            "Synonyms", ", ".join(relations.get("synonyms") or []), key=key("synonyms")
        )
        right.text_input(
            "Antonyms", ", ".join(relations.get("antonyms") or []), key=key("antonyms")
        )
        st.form_submit_button("Save", type="primary", on_click=_save, args=(word_id,))
    with st.popover("Delete this word"):
        history = f" and {count(reviews, 'review record')}" if reviews else ""
        st.write(
            f"This permanently deletes “{md(word)}”{history}. It cannot be undone."
        )
        st.button("Delete", on_click=_delete, args=(word_id, word))


def page():
    st.title("Library")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        text = st.text_input("Search words or definitions", placeholder="e.g. confine")
        which = st.segmented_control(
            "Show", list(FILTERS), default="All", required=True
        )
    with review.get_conn() as conn:
        rows = search(conn, text.strip(), which)
        st.caption(f"{count(len(rows), 'word')}. Tick the box on the left to edit one.")
        if not rows:
            return
        table = pd.DataFrame(
            [
                (w, d, "Not learned" if due is None else due.isoformat(), at)
                for _, w, d, due, at in rows
            ],
            columns=["Word", "Definition", "Next review", "Added"],
        )
        picked = st.dataframe(
            table,
            key=f"lib-table-{which}-{text}-{st.session_state.get('lib_round', 0)}",
            hide_index=True,
            height=360,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "Word": st.column_config.TextColumn(width="small"),
                "Definition": st.column_config.TextColumn(width="large"),
            },
        ).selection.rows
        if picked and picked[0] < len(rows):
            _editor(conn, rows[picked[0]][0])


if __name__ == "__main__":
    assert _split("a, b、c,,") == ["a", "b", "c"]
    print("OK  library")
