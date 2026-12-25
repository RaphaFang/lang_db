"""Reading: Qwen writes a short text with words that are due, so they show up in context."""

import random
import re

import streamlit as st

from ui import waiting
from ui.drills import play
from ui.waiting import md
from widget_srs import coach, drill, llm, review, speech, store

TOPICS = [
    "Daily life",
    "Work",
    "Technology",
    "Travel",
    "Mystery story",
    "History",
    "Science news",
]


def generate():
    with review.get_conn() as conn:
        cards = [
            c for c in review.due_cards(conn) if re.fullmatch(r"[A-Za-z' -]+", c[1])
        ]
        cards = random.sample(cards, min(9, len(cards)))
        with conn.cursor() as cur:
            cur.execute(
                "SELECT word, definition FROM voc_t WHERE id = ANY(%s)",
                ([c[0] for c in cards],),
            )
            words = cur.fetchall()
    if not words:
        st.toast("No words are due today. Come back tomorrow.")
        return
    waiting.start(
        "reading",
        coach.write_reading,
        words,
        st.session_state.get("topic") or TOPICS[0],
    )


def highlight(text, words):
    spans = sorted(m.span() for w in words for m in drill.pattern(w).finditer(text))
    out, at = "", 0
    for a, b in spans:
        if a >= at:
            out += md(text[at:a]) + f":primary[**{md(text[a:b])}**]"
            at = b
    return out + md(text[at:])


def _finish(entry_id, words):
    """After the answers are checked, count one reading per learned word, once per text."""
    entries = store.load("readings", [])
    entry = next(e for e in entries if e["id"] == entry_id)
    if entry.get("read"):
        return
    entry["read"] = True
    store.save("readings", entries)
    with review.get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM voc_t WHERE word = ANY(%s)", (words,))
        for (word_id,) in cur.fetchall():
            drill.record(conn, word_id, "reading_count", True)


def _show(entry):
    i = entry["id"]
    st.header(md(entry["title"]), anchor=False)
    full = "\n".join(p["english"] for p in entry["paragraphs"])
    if speech.available() and st.toggle("Read aloud", key=f"listen-{i}"):
        play(full)
    chinese = st.toggle("Show Chinese translation", key=f"zh-{i}")
    for p in entry["paragraphs"]:
        st.markdown(highlight(p["english"], entry["targets"]))
        if chinese:
            st.caption(md(p["chinese"]))

    used = [w for w in entry["targets"] if drill.pattern(w).search(full)]
    with st.expander(f"Target words in this text ({len(used)})"):
        with review.get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT word, definition FROM voc_t WHERE word = ANY(%s)", (used,)
            )
            for word, definition in cur.fetchall():
                st.markdown(f"**{md(word)}** — {md(definition or '')}")

    if entry["questions"]:
        st.subheader("Did you get it?", anchor=False)
        with st.form(f"read-{i}"):
            picks = [
                st.radio(
                    f"{n}. {md(q['question'])}",
                    q["options"],
                    format_func=md,
                    index=None,
                    key=f"{i}-q{n}",
                )
                for n, q in enumerate(entry["questions"], 1)
            ]
            sent = st.form_submit_button("Check answers", type="primary")
        if sent:
            for n, (q, pick) in enumerate(
                zip(entry["questions"], picks, strict=True), 1
            ):
                ok = pick == q["answer"]
                mark = ":green[:material/check:]" if ok else ":red[:material/close:]"
                st.markdown(f"{mark} {n}. **{md(q['answer'])}** — {md(q['reason'])}")
            _finish(i, used)


def page():
    st.title("Reading")
    st.caption(f"Written by {llm.MODEL} with the words due today")
    new = waiting.wait("reading", "Writing the text, about a minute", "Once upon")
    if new:
        st.session_state["reading-pick"] = new
    if not waiting.busy("reading"):
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.selectbox(
                "Topic", TOPICS, key="topic", accept_new_options=True, width=260
            )
            st.button("Write a new one", type="primary", on_click=generate)

    entries = {e["id"]: e for e in store.load("readings", [])}
    if not entries:
        return
    if st.session_state.get("reading-pick") not in entries:
        st.session_state["reading-pick"] = next(iter(entries))
    st.divider()
    pick = st.selectbox(
        "Text",
        list(entries),
        format_func=lambda k: (
            entries[k]["title"] + (" (read)" if entries[k].get("read") else "")
        ),
        key="reading-pick",
    )
    _show(entries[pick])
