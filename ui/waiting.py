"""等待畫面：七款純 CSS 動畫、預覽頁，以及背景工作的共用等待流程。"""

import html
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

from widget_srs import store

BASE = """
.wa { height: 128px; display: flex; align-items: center; justify-content: center;
      position: relative; overflow: hidden; --hot: #ff4b4b;
      --dim: color-mix(in srgb, currentColor 22%, transparent);
      --face: color-mix(in srgb, currentColor 9%, Canvas); }
.wa * { box-sizing: border-box; }
@media (prefers-reduced-motion: reduce) {
  .wa *, .wa *::before, .wa *::after { animation: none !important; } }
"""

FLIP = """
.wa-flip { perspective: 640px; }
.wa-flip .card { position: relative; width: 168px; height: 92px; transform-style: preserve-3d;
  animation: wa-flip 4.2s cubic-bezier(.65,0,.25,1) infinite; }
.wa-flip .side { position: absolute; inset: 0; border-radius: 10px; backface-visibility: hidden;
  background: var(--face); border: 1px solid var(--dim); padding: 0 14px;
  display: flex; flex-direction: column; justify-content: center; gap: 9px; }
.wa-flip .front { align-items: center; font-weight: 700; }
.wa-flip .back { transform: rotateY(180deg); }
.wa-flip .back i { height: 6px; border-radius: 3px; background: var(--dim); transform-origin: left;
  animation: wa-line 4.2s ease-out infinite; }
.wa-flip .back i:nth-child(1) { width: 45%; background: var(--hot); }
.wa-flip .back i:nth-child(2) { width: 100%; animation-delay: .12s; }
.wa-flip .back i:nth-child(3) { width: 74%; animation-delay: .24s; }
@keyframes wa-flip { 0%,18% { transform: rotateY(0) } 45%,70% { transform: rotateY(180deg) }
  97%,100% { transform: rotateY(360deg) } }
@keyframes wa-line { 0%,34% { transform: scaleX(0) } 58%,100% { transform: scaleX(1) } }
"""

TYPE = """
.wa-type span { font-family: ui-monospace, Menlo, monospace; font-size: 26px; white-space: pre;
  display: inline-block; opacity: 0; animation: wa-key 3.6s infinite; animation-delay: var(--d); }
.wa-type b { width: 3px; height: 32px; margin-left: 4px; background: var(--hot);
  animation: wa-caret .9s steps(1) infinite; }
@keyframes wa-key { 0% { opacity: 0; transform: translateY(5px) } 3%,72% { opacity: 1; transform: none }
  80%,100% { opacity: 0 } }
@keyframes wa-caret { 50% { opacity: 0 } }
"""

WAVE = """
.wa-wave span { font-size: 30px; font-weight: 700; white-space: pre; display: inline-block;
  animation: wa-wave 1.9s ease-in-out infinite; animation-delay: var(--d); }
@keyframes wa-wave { 0%,60%,100% { transform: none; opacity: .45 }
  28% { transform: translateY(-15px); opacity: 1; color: var(--hot) } }
"""

STACK = """
.wa-stack .deck { position: relative; width: 150px; height: 84px; }
.wa-stack .deck div { position: absolute; inset: 0; border-radius: 10px; background: var(--face);
  border: 1px solid var(--dim); display: flex; align-items: center; justify-content: center;
  font-weight: 700; animation: wa-deal 4.8s cubic-bezier(.6,0,.2,1) infinite; }
.wa-stack .deck div:nth-child(1) { animation-delay: 0s }
.wa-stack .deck div:nth-child(2) { animation-delay: -1.6s }
.wa-stack .deck div:nth-child(3) { animation-delay: -3.2s }
@keyframes wa-deal {
  0%,20%   { transform: none; z-index: 3; opacity: 1 }
  28%      { transform: translateX(86px) rotate(8deg); z-index: 3; opacity: 1 }
  29%      { z-index: 0 }
  38%,53%  { transform: translateY(-20px) scale(.86); z-index: 0; opacity: .4 }
  66%,86%  { transform: translateY(-10px) scale(.93); z-index: 1; opacity: .7 }
  100%     { transform: none; z-index: 3; opacity: 1 } }
"""

ORBIT = """
.wa-orbit strong { font-size: 16px; z-index: 2; }
.wa-orbit .ring { position: absolute; border: 1px solid var(--dim); border-radius: 50%;
  animation: wa-spin linear infinite; }
.wa-orbit .ring::before, .wa-orbit .ring::after { content: ""; position: absolute; border-radius: 50%; }
.wa-orbit .ring::before { width: 9px; height: 9px; top: -5px; left: 50%; background: var(--hot);
  box-shadow: 0 0 12px var(--hot); }
.wa-orbit .ring::after { width: 5px; height: 5px; bottom: 12%; left: 12%; background: currentColor; opacity: .7; }
.wa-orbit .tilt { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  transform: scaleY(.42); }
.wa-orbit .ring:nth-child(1) { width: 170px; height: 170px; animation-duration: 5s }
.wa-orbit .ring:nth-child(2) { width: 230px; height: 230px; animation-duration: 8s; animation-direction: reverse }
.wa-orbit .ring:nth-child(3) { width: 290px; height: 290px; animation-duration: 13s }
@keyframes wa-spin { to { transform: rotate(360deg) } }
"""

DOTS = """
.wa-dots .grid { display: grid; grid-template-columns: repeat(17, 6px); gap: 7px; }
.wa-dots i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; opacity: .14;
  animation: wa-dot 2.2s ease-in-out infinite; animation-delay: var(--d); }
@keyframes wa-dot { 0%,55%,100% { opacity: .14; transform: scale(.8) }
  22% { opacity: 1; transform: scale(1.45); background: var(--hot) } }
"""

INK = """
.wa-ink div { position: relative; font-family: "Snell Roundhand", "Apple Chancery", cursive;
  font-size: 40px; line-height: 1.5; padding: 0 16px; white-space: nowrap;
  animation: wa-ink 4.6s cubic-bezier(.45,.05,.4,1) infinite; }
.wa-ink div::after { content: ""; position: absolute; left: 10px; right: 10px; bottom: 6px; height: 2px;
  border-radius: 2px; background: var(--hot); transform-origin: left;
  animation: wa-under 4.6s ease-out infinite; }
@keyframes wa-ink { 0% { clip-path: inset(-20px 100% -20px 0); opacity: 1 } 48%,84% { clip-path: inset(-20px); opacity: 1 }
  97%,100% { clip-path: inset(-20px); opacity: 0 } }
@keyframes wa-under { 0%,48% { transform: scaleX(0) } 64%,100% { transform: scaleX(1) } }
"""


def _letters(word, step):
    return "".join(
        f'<span style="--d:{i * step:.2f}s">{html.escape(c)}</span>'
        for i, c in enumerate(word)
    )


def _dots():
    # 從中心往外一圈一圈亮
    return "".join(
        f'<i style="--d:{((x - 8) ** 2 + (2 * (y - 2)) ** 2) ** 0.5 * 0.11:.2f}s"></i>'
        for y in range(5)
        for x in range(17)
    )


# 代號: (名稱, CSS, 產生內容)
STYLES = {
    "flip": (
        "翻卡片",
        FLIP,
        lambda w: (
            f'<div class="card"><div class="side front">{html.escape(w)}</div>'
            '<div class="side back"><i></i><i></i><i></i></div></div>'
        ),
    ),
    "orbit": (
        "星軌",
        ORBIT,
        lambda w: (
            '<div class="tilt"><div class="ring"></div><div class="ring"></div>'
            f'<div class="ring"></div></div><strong>{html.escape(w)}</strong>'
        ),
    ),
    "ink": ("手寫墨水", INK, lambda w: f"<div>{html.escape(w)}</div>"),
    "wave": ("字母波浪", WAVE, lambda w: _letters(w, 0.09)),
    "type": ("打字機", TYPE, lambda w: _letters(w, 0.11) + "<b></b>"),
    "stack": (
        "洗牌",
        STACK,
        lambda w: f'<div class="deck">{f"<div>{html.escape(w)}</div>" * 3}</div>',
    ),
    "dots": ("點陣漣漪", DOTS, lambda w: f'<div class="grid">{_dots()}</div>'),
}


def current():
    name = store.load("settings", {}).get("waiting")
    return name if name in STYLES else "flip"


def choose(name):
    store.save("settings", {**store.load("settings", {}), "waiting": name})


def choose_next():
    names = list(STYLES)
    choose(names[(names.index(current()) + 1) % len(names)])


def animation(word, style=None):
    word = word if len(word) <= 18 else word[:17] + "…"
    style = style or current()
    _, css, body = STYLES[style]
    st.html(f'<style>{BASE}{css}</style><div class="wa wa-{style}">{body(word)}</div>')


def panel(text, word, key, switch=True):
    """動畫＋一行說明。說明跟動畫分開放，文字更新時動畫不會重來。"""
    animation(word)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(text, width="stretch")
        if switch:
            st.button(
                "換一款", key=f"next-{key}", type="tertiary", on_click=choose_next
            )


def queue(rows, height=132):
    """可以捲動的排隊清單。rows：[(狀態, 單字), ...]"""
    marks = {
        "ready": ":green[:material/check:]",
        "working": ":primary[:material/edit:]",
        "queued": ":gray[:material/more_horiz:]",
        "error": ":red[:material/error:]",
    }
    lines = [
        f"{marks[s]} {'**' + md(w) + '**' if s == 'working' else ':gray[' + md(w) + ']'}"
        for s, w in rows
    ]
    with st.container(height=height, border=False):
        st.markdown("  \n".join(lines))


def md(text):
    """讓單字或模型寫的文字照原樣顯示，不被當成 Markdown。"""
    return "".join("\\" + c if c in r"\`*_[]<>#$~:|" else c for c in text)


# ---------------------------------------------------------------- 背景工作


@st.cache_resource
def _jobs():
    return ThreadPoolExecutor(1), {}


def start(kind, fn, *args):
    """在背景執行 fn，換頁也不會中斷。同一種工作一次只跑一個。"""
    pool, jobs = _jobs()
    if kind not in jobs:
        jobs[kind] = pool.submit(fn, *args)


def busy(kind):
    return kind in _jobs()[1]


def wait(kind, text, word):
    """還在跑就顯示動畫並回傳 None；跑完回傳結果（只回傳一次）。"""
    jobs = _jobs()[1]
    job = jobs.get(kind)
    if job is None:
        return None
    if job.done():
        jobs.pop(kind, None)
        if job.exception():
            st.error(f"沒有完成，可以再試一次：{job.exception()}")
            return None
        return job.result()

    @st.fragment(run_every=2)
    def watch():
        if job.done():
            st.rerun()
        with st.container(border=True):
            panel(text, word, kind)

    watch()
    return None


# ---------------------------------------------------------------- 預覽頁


def page():
    st.title("等待動畫")
    word = st.text_input("用這個字試播", "serendipity", max_chars=18) or "serendipity"
    now = current()

    st.subheader("實際等待時的樣子", anchor=False)
    with st.container(border=True):
        panel(f"正在寫「{md(word)}」，第 3 / 7 個", word, "demo")
        st.progress(2 / 7)
        queue(
            [("ready", "placate"), ("ready", "wistful"), ("working", word)]
            + [("queued", w) for w in ("brazen", "ephemeral", "tacit", "hitch a ride")]
        )

    st.subheader("全部款式", anchor=False)
    columns = st.columns(2)
    for i, (name, (label, _, _)) in enumerate(STYLES.items()):
        with columns[i % 2].container(border=True):
            animation(word, name)
            with st.container(horizontal=True, vertical_alignment="center"):
                st.markdown(f"**{label}**", width="stretch")
                st.button(
                    "使用中" if name == now else "用這個",
                    key=f"use-{name}",
                    disabled=name == now,
                    on_click=choose,
                    args=(name,),
                )
