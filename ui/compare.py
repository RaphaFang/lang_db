"""Similar words: the closest words in the library, compared by Qwen, with a quiz."""

import streamlit as st

from ui import waiting
from ui.waiting import md
from widget_srs import coach, llm, review, store


@st.cache_data(ttl=600, show_spinner=False)
def groups():
    with review.get_conn() as conn:
        return coach.confusable(conn)


@st.cache_data(ttl=60, show_spinner=False)
def all_words():
    with review.get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT word FROM voc_t ORDER BY lower(word)")
        return [w for (w,) in cur.fetchall()]


def generate(words):
    with review.get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT word, definition FROM voc_t WHERE word = ANY(%s)", (list(words),)
        )
        found = dict(cur.fetchall())
    waiting.start(
        "compare", coach.compare, [(w, found[w]) for w in words if w in found]
    )


def _picker():
    done = {tuple(sorted(e["group"])) for e in store.load("comparisons", [])}
    fresh = [g for g in groups() if tuple(sorted(g)) not in done]
    if fresh:
        st.caption("The sets that are easiest to mix up. Pick one to start:")
        with st.container(horizontal=True):
            for g in fresh[:6]:
                st.button(" / ".join(g), on_click=generate, args=(g,))
    with st.expander("Choose your own words"):
        mine = st.multiselect("2 to 4 words", all_words(), max_selections=4)
        st.button(
            "Compare these words",
            disabled=len(mine) < 2,
            on_click=generate,
            args=(mine,),
        )


def _show(entry):
    i = entry["id"]
    st.subheader(" / ".join(md(w) for w in entry["group"]), anchor=False)
    st.write(md(entry["summary"]))
    for w in entry["words"]:
        with st.container(border=True):
            st.markdown(f"**{md(w['word'])}** — {md(w['core'])}")
            st.caption(md(w["usage"]))
            st.markdown(f"_{md(w['example'])}_")

    if not entry["questions"]:
        return
    st.subheader("Quiz", anchor=False)
    with st.form(f"quiz-{i}"):
        picks = [
            st.radio(
                f"{n}. {md(q['sentence'])}",
                entry["group"],
                index=None,
                horizontal=True,
                key=f"{i}-{n}",
            )
            for n, q in enumerate(entry["questions"], 1)
        ]
        sent = st.form_submit_button("Check answers", type="primary")
    if sent:
        right = 0
        for n, (q, pick) in enumerate(zip(entry["questions"], picks, strict=True), 1):
            ok = pick == q["answer"]
            right += ok
            mark = ":green[:material/check:]" if ok else ":red[:material/close:]"
            st.markdown(f"{mark} {n}. **{md(q['answer'])}** — {md(q['reason'])}")
        st.write(f"{right} of {len(picks)} correct.")


def page():
    st.title("Similar words")
    st.caption(f"Explained by {llm.MODEL}")
    new = waiting.wait("compare", "Comparing the words, about a minute", "A / B")
    if new:
        st.session_state["compare-pick"] = new
    if not waiting.busy("compare"):
        _picker()

    entries = {e["id"]: e for e in store.load("comparisons", [])}
    if not entries:
        return
    if st.session_state.get("compare-pick") not in entries:
        st.session_state["compare-pick"] = next(iter(entries))
    st.divider()
    pick = st.selectbox(
        "Compared so far",
        list(entries),
        format_func=lambda k: " / ".join(entries[k]["group"]),
        key="compare-pick",
    )
    _show(entries[pick])
