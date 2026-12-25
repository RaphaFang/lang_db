"""今天：現在該做什麼，以及這陣子學得怎麼樣。"""

from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from ui.waiting import md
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
    """連續有複習的天數；今天還沒複習不算中斷。"""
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
            "日期": [f"{d.month}/{d.day}" for d in days],
            unit: [counts.get(d, 0) for d in days],
        }
    )
    st.altair_chart(
        alt.Chart(data, height=170)
        .mark_bar(size=18, cornerRadiusEnd=4, color=blue)
        .encode(
            x=alt.X("日期", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y(unit, title=None, axis=alt.Axis(tickMinStep=1, tickCount=4)),
            tooltip=["日期", unit],
        )
    )


def page(pages):
    """pages：{名稱: st.Page}，用來放連結。"""
    st.title("今天")
    with review.get_conn() as conn:
        d = load(conn)
    today = date.today()

    for col, (label, value) in zip(
        st.columns(4),
        (
            ("到期", d["due"]),
            ("今天可學的新字", d["new"]),
            ("連續天數", streak([day for day, _ in d["log"]], today)),
            ("學過", f"{d['learned']} / {d['total']}"),
        ),
        strict=True,
    ):
        col.metric(label, value)

    st.subheader("建議順序", anchor=False)
    for name, why in (
        ("複習", "先把到期的字想過一遍，這是排程的核心。"),
        ("填空", "同一批字換個方向：看中文，自己拼出英文。"),
        ("聽寫", "確認聽得出來，不只是看得懂。"),
        ("短文", "在文章裡再遇到這些字一次。"),
        ("Writing practice", "最後自己寫，讓 Qwen 批改。"),
    ):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.page_link(pages[name], width=190)
            st.caption(why, width="stretch")

    left, right = st.columns(2)
    with left:
        st.subheader("過去 14 天複習次數", anchor=False)
        counts = pd.Series([day for day, _ in d["log"]]).value_counts().to_dict()
        past = [today - timedelta(days=n) for n in range(13, -1, -1)]
        if any(counts.get(day) for day in past):
            bars(counts, past, "次數")
        else:
            st.caption("這 14 天還沒有複習紀錄。")
    with right:
        st.subheader("未來 14 天到期", anchor=False)
        future = [today + timedelta(days=n) for n in range(1, 15)]
        if any(d["ahead"].get(day) for day in future):
            bars(d["ahead"], future, "字數")
        else:
            st.caption("目前沒有排在未來的字；複習之後就會出現。")

    if d["hard"]:
        st.subheader("最常卡住的字", anchor=False)
        for word, definition, forgot, missed in d["hard"]:
            notes = [f"複習忘記 {forgot} 次"] * bool(forgot)
            notes += [f"練習答錯 {missed} 次"] * bool(missed)
            with st.expander(f"**{md(word)}**　:gray[{'，'.join(notes)}]"):
                st.write(md(definition or ""))


if __name__ == "__main__":
    t = date(2026, 3, 10)
    ago = lambda n: t - timedelta(days=n)  # noqa: E731
    assert streak([], t) == 0
    assert streak([ago(1), ago(2)], t) == 2  # 今天還沒做，不算斷
    assert streak([t, ago(1), ago(3)], t) == 2
    assert streak([ago(2)], t) == 0
    print("OK  today")
