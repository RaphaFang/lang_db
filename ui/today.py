"""Today: what to do now and how the last weeks went."""

from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from ui.waiting import count, md
from widget_srs import review


def load(conn):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT count(*), count(l.word_id),
                      count(*) FILTER (WHERE l.next_review_date <= CURRENT_DATE)
               FROM voc_t v LEFT JOIN learning_t l ON l.word_id = v.id"""
        )
        total, learned, due = cur.fetchone()
        cur.execute("SELECT reviewed_at, rating FROM review_log_t")
        log = [(at.astimezone().date(), r) for at, r in cur.fetchall()]
        cur.execute(
            """SELECT next_review_date, count(*) FROM learning_t
               WHERE next_review_date > CURRENT_DATE GROUP BY 1"""
        )
        ahead = dict(cur.fetchall())
        cur.execute(
            """SELECT v.word, v.definition,
                      count(r.id) FILTER (WHERE r.rating = 1) AS forgot,
                      coalesce(l.failure_count, 0) AS missed
               FROM learning_t l JOIN voc_t v ON v.id = l.word_id
               LEFT JOIN review_log_t r ON r.word_id = v.id
               GROUP BY v.id, l.failure_count
               HAVING count(r.id) FILTER (WHERE r.rating = 1) > 0
                      OR coalesce(l.failure_count, 0) > 0
               ORDER BY count(r.id) FILTER (WHERE r.rating = 1)
                        + coalesce(l.failure_count, 0) DESC, v.word
               LIMIT 10"""
        )
        hard = cur.fetchall()
    return {
        "total": total,
        "learned": learned,
        "due": due,
        "new": min(review.new_quota(conn), total - learned),
        "log": log,
        "ahead": ahead,
        "hard": hard,
    }


def streak(days, today):
    """Days in a row with a review; not having reviewed yet today does not break it."""
    days = set(days)
    day = today if today in days else today - timedelta(days=1)
    n = 0
    while day in days:
        n, day = n + 1, day - timedelta(days=1)
    return n


def bars(counts, days, unit):
    blue = "#257de0" if st.context.theme.type == "light" else "#338ced"
    data = pd.DataFrame(
        {
            "Date": [f"{d.month}/{d.day}" for d in days],
            unit: [counts.get(d, 0) for d in days],
        }
    )
    st.altair_chart(
        alt.Chart(data, height=170)
        .mark_bar(size=18, cornerRadiusEnd=4, color=blue)
        .encode(
            x=alt.X("Date", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y(unit, title=None, axis=alt.Axis(tickMinStep=1, tickCount=4)),
            tooltip=["Date", unit],
        )
    )


def page(pages):
    """pages: {title: st.Page}, for the links."""
    st.title("Today")
    with review.get_conn() as conn:
        d = load(conn)
    today = date.today()

    for col, (label, value) in zip(
        st.columns(4),
        (
            ("Due", d["due"]),
            ("New words today", d["new"]),
            ("Day streak", streak([day for day, _ in d["log"]], today)),
            ("Learned", f"{d['learned']} / {d['total']}"),
        ),
        strict=True,
    ):
        col.metric(label, value)

    st.subheader("Suggested order", anchor=False)
    for name, why in (
        ("Review", "Recall the due words first. The schedule is built on this."),
        ("Fill in the blank", "The other direction: read the meaning, spell the word."),
        ("Dictation", "Check that you know the word by ear too."),
        ("Reading", "Meet the same words again in a text."),
        ("Writing practice", "Finish by using them yourself. Qwen grades it."),
    ):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.page_link(pages[name], width=190)
            st.caption(why, width="stretch")

    left, right = st.columns(2)
    with left:
        st.subheader("Reviews, last 14 days", anchor=False)
        counts = pd.Series([day for day, _ in d["log"]]).value_counts().to_dict()
        past = [today - timedelta(days=n) for n in range(13, -1, -1)]
        if any(counts.get(day) for day in past):
            bars(counts, past, "Reviews")
        else:
            st.caption("No reviews in the last 14 days.")
    with right:
        st.subheader("Due, next 14 days", anchor=False)
        future = [today + timedelta(days=n) for n in range(1, 15)]
        if any(d["ahead"].get(day) for day in future):
            bars(d["ahead"], future, "Words")
        else:
            st.caption(
                "Nothing is scheduled yet. Words appear here after you review them."
            )

    if d["hard"]:
        st.subheader("Words you miss most", anchor=False)
        for word, definition, forgot, missed in d["hard"]:
            notes = [f"forgotten {count(forgot, 'time')} in review"] * bool(forgot)
            notes += [f"missed {count(missed, 'time')} in practice"] * bool(missed)
            with st.expander(f"**{md(word)}** :gray[{', '.join(notes)}]"):
                st.write(md(definition or ""))


if __name__ == "__main__":
    t = date(2026, 3, 10)
    ago = lambda n: t - timedelta(days=n)  # noqa: E731
    assert streak([], t) == 0
    assert streak([ago(1), ago(2)], t) == 2  # nothing yet today does not break it
    assert streak([t, ago(1), ago(3)], t) == 2
    assert streak([ago(2)], t) == 0
    print("OK  today")
