"""單字介面的進入點：複習、加字、Writing practice 在這裡，其他頁在 ui/。

啟動：streamlit run app.py
"""

import streamlit as st

from ui import compare, drills, library, reading, today, waiting
from widget_srs import add_words, embed, jobs, llm, models, practice, review, speech

st.set_page_config(page_title="lang_db", page_icon=":material/menu_book:")


@st.cache_resource
def worker():
    return jobs.Worker(jobs.DRAFTS_FILE)


def split_list(text):
    return [s.strip() for s in text.replace("、", ",").split(",") if s.strip()]


# ---------------------------------------------------------------- 加字


def queue_words():
    words = [w.strip() for w in st.session_state.new_words.splitlines() if w.strip()]
    with review.get_conn() as conn:
        known = add_words.existing_words(conn, words)
    worker().submit([w for w in words if w.lower() not in known])
    st.session_state.new_words = ""
    if known:
        st.toast("已經在字庫裡：" + "、".join(sorted(known)))


def save_draft(draft_id):
    f = {
        k: st.session_state[f"{draft_id}-{k}"].strip()
        for k in add_words.Card.model_fields
    }
    if not f["word"]:
        st.toast("單字不能空白。", icon=":material/error:")
        return
    f["synonyms"], f["antonyms"] = split_list(f["synonyms"]), split_list(f["antonyms"])
    with review.get_conn() as conn:
        inserted = add_words.insert(conn, [add_words.Card(**f)])
    if not inserted:
        st.toast(f"「{f['word']}」已經在字庫裡，沒有存入。", icon=":material/error:")
        return
    worker().remove(draft_id)
    st.toast(f"已存入「{f['word']}」", icon=":material/check:")


def release_model(name):
    try:
        freed = models.release(name)
    except Exception as e:
        st.toast(f"連不上 Ollama：{e}", icon=":material/error:")
        return
    st.toast(f"已釋放 {name}" if freed else f"{name} 本來就不在記憶體裡")


def progress_mark():
    """有卡片寫好、向量算完或失敗時會變。"""
    w = worker()
    settled = sum(d["status"] in (jobs.READY, jobs.ERROR) for d in w.snapshot())
    return settled, w.writing(), w.embed_busy()


def refresh_if_changed():
    if progress_mark() != st.session_state.mark:
        st.rerun()  # 整頁重畫一次，把新結果放上來


def writing_status():
    refresh_if_changed()
    drafts = worker().snapshot()
    if not any(d["status"] in (jobs.WORKING, jobs.QUEUED) for d in drafts):
        return
    done = sum(d["status"] in (jobs.READY, jobs.ERROR) for d in drafts)
    now = next((d["input"] for d in drafts if d["status"] == jobs.WORKING), None)
    waiting.panel(
        f"正在寫「{waiting.md(now)}」，第 {done + 1} / {len(drafts)} 個"
        if now
        else "準備中",
        now or "…",
        "write",
    )
    st.progress(done / len(drafts))
    if len(drafts) > 1:
        waiting.queue([(d["status"], d["input"]) for d in drafts])


def embed_status():
    refresh_if_changed()
    w = worker()
    if w.embedding:
        done, total = w.embedding
        waiting.panel(f"計算中 {done} / {total or '…'}", "vector", "embed")
        st.progress(done / total if total else 0.0)
    elif w.embed_wanted:
        st.info("等卡片寫完就開始。", icon=":material/hourglass_top:")


def live(draw, busy):
    """忙的時候每 2 秒更新這一小塊，閒著就完全不更新。"""
    st.fragment(draw, run_every=2 if busy else None)()


def draft_editor(d):
    i, c = d["id"], d["card"]
    with st.form(i, enter_to_submit=False):  # 中文輸入法選字也按 Enter，別誤存
        if c["word"].lower() != d["input"].lower():
            st.caption(f"你輸入的是「{d['input']}」，已更正拼字。")
        left, right = st.columns(2)
        left.text_input("單字", c["word"], key=f"{i}-word")
        right.text_input("音標", c["pronunciation"], key=f"{i}-pronunciation")
        st.text_area("解釋", c["definition"], key=f"{i}-definition")
        st.text_area(
            "日常例句", c["daily_sentence"], key=f"{i}-daily_sentence", height=68
        )
        st.text_area(
            "學術例句", c["academic_sentence"], key=f"{i}-academic_sentence", height=68
        )
        left, right = st.columns(2)
        left.text_input("近義詞", ", ".join(c["synonyms"]), key=f"{i}-synonyms")
        right.text_input("反義詞", ", ".join(c["antonyms"]), key=f"{i}-antonyms")
        with st.container(horizontal=True):
            st.form_submit_button(
                "存入字庫", type="primary", on_click=save_draft, args=(i,)
            )
            st.form_submit_button("重新產生", on_click=worker().retry, args=(i,))
            st.form_submit_button("捨棄", on_click=worker().remove, args=(i,))


def write_step(busy):
    st.subheader("1. 寫卡片", anchor=False)
    st.caption(llm.MODEL)
    st.text_area(
        "想學的單字或片語，一行一個",
        key="new_words",
        placeholder="serendipity\nbite the bullet",
    )
    with st.container(horizontal=True):
        st.button("產生卡片", type="primary", on_click=queue_words)
        if not llm.is_claude():
            st.button(
                "釋放模型",
                key="release-llm",
                disabled=busy,
                on_click=release_model,
                args=(llm.MODEL,),
            )
    live(writing_status, busy)


def embed_step(busy, waiting):
    st.subheader("2. 算向量", anchor=False)
    st.caption(embed.MODEL)
    if waiting:
        names = "、".join(w for _, w in waiting[:10])
        more = f" 等 {len(waiting)} 個字" if len(waiting) > 10 else ""
        st.write(f"還沒有向量：{names}{more}")
    else:
        st.write("字庫裡的字都有向量了。存入新卡片後再來算。")
    with st.container(horizontal=True):
        st.button(
            "計算向量",
            type="primary",
            disabled=busy or not waiting,
            on_click=worker().request_embeddings,
        )
        st.button(
            "釋放模型",
            key="release-embed",
            disabled=busy,
            on_click=release_model,
            args=(embed.MODEL,),
        )
    live(embed_status, busy)
    if worker().embed_error:
        st.error(f"沒算完，可以再按一次「計算向量」：{worker().embed_error}")


def card_results():
    drafts = [d for d in worker().snapshot() if d["status"] in (jobs.READY, jobs.ERROR)]
    if not drafts:
        st.caption("寫好的卡片會出現在這裡，改完再存入字庫。")
    for d in drafts:
        if d["status"] == jobs.READY:
            draft_editor(d)
            continue
        i = d["id"]
        st.error(f"「{d['input']}」產生失敗：{d['error']}")
        with st.container(horizontal=True):
            st.button("重試", key=f"retry-{i}", on_click=worker().retry, args=(i,))
            st.button("捨棄", key=f"drop-{i}", on_click=worker().remove, args=(i,))


def vector_results(conn):
    done = worker().embedded[:50]
    if not done:
        st.caption("算好向量的字會列在這裡，旁邊是字庫裡意思最接近的 5 個字。")
        return
    st.table(
        [
            {
                "單字": word,
                "最接近的字": "、".join(w for w, _ in embed.similar(conn, i)),
            }
            for i, word in done
        ]
    )


def add_page():
    st.title("加字")
    st.session_state.mark = progress_mark()
    _, writing, embedding = st.session_state.mark
    with review.get_conn() as conn:
        left, right = st.columns(2)
        with left.container(border=True, height="stretch"):
            write_step(writing)
        with right.container(border=True, height="stretch"):
            embed_step(embedding, embed.missing(conn))
        cards, vectors = st.tabs(["卡片結果", "向量結果"])
        with cards:
            card_results()
        with vectors:
            vector_results(conn)


# ---------------------------------------------------------------- 複習

RATINGS = {1: "忘了", 2: "吃力", 3: "記得", 4: "很熟"}


def days(n):
    if n < 60:
        return f"{n} 天"
    return f"{n / 30:.0f} 個月" if n < 365 else f"{n / 365:.1f} 年"


def start_review():
    with review.get_conn() as conn:
        cards = review.due_cards(conn)
    st.session_state.review = {
        "ids": [c[0] for c in cards],
        "new": {c[0] for c in cards if c[3] is None},
        "pos": 0,
        "done": 0,
        "shown": False,
    }


def reveal():
    st.session_state.review["shown"] = True


def advance(word_id, rating=None):
    s = st.session_state.review
    # 連按兩下時，第二下會帶著上一張卡的 id 進來，直接忽略
    if s["pos"] >= len(s["ids"]) or s["ids"][s["pos"]] != word_id:
        return
    if rating:
        with review.get_conn() as conn:
            out = review.apply_review(conn, word_id, rating)
        s["done"] += 1
        st.toast(f"{RATINGS[rating]}，{days(out['interval'])}後再複習")
    s["pos"] += 1
    s["shown"] = False


def review_page():
    st.title("複習")
    if "review" not in st.session_state:
        start_review()
    s = st.session_state.review
    total = len(s["ids"])
    if s["pos"] >= total:
        if total:
            st.success(f"這一輪結束，複習了 {s['done']} 個字。")
        else:
            st.info("今天沒有要複習的字了。")
        st.button("重新整理", on_click=start_review)
        return

    word_id = s["ids"][s["pos"]]
    with review.get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT word, pronunciation, definition, sentences, relations FROM voc_t WHERE id = %s",
                (word_id,),
            )
            word, ipa, definition, sentences, relations = cur.fetchone()
        near = embed.similar(conn, word_id) if s["shown"] else []
        ahead = review.preview(conn, word_id) if s["shown"] else {}

    st.progress(s["pos"] / total, f"{s['pos'] + 1} / {total}")
    with st.container(border=True):
        if word_id in s["new"]:
            st.badge("新字")
        st.header(word, anchor=False)
        if ipa:
            st.caption(ipa)
        if speech.available() and st.button(
            "聽發音", icon=":material/volume_up:", shortcut="P", key=f"say-{word_id}"
        ):
            drills.play(word)
        if s["shown"]:
            st.write(definition)
            for sentence in sentences or []:
                st.markdown(f"- {sentence}")
            relations = relations or {}
            for label, words in (
                ("近義", relations.get("synonyms")),
                ("反義", relations.get("antonyms")),
                ("語意相近", [w for w, _ in near]),
            ):
                if words:
                    st.caption(f"{label}：{', '.join(words)}")

    if s["shown"]:
        for col, (r, label) in zip(st.columns(4), RATINGS.items(), strict=True):
            col.button(
                f"{label} · {days(ahead[r])}",
                key=f"rate-{r}",
                shortcut=str(r),
                width="stretch",
                on_click=advance,
                args=(word_id, r),
            )
    else:
        with st.container(horizontal=True):
            st.button("看解釋", type="primary", shortcut="Space", on_click=reveal)
            st.button("跳過", shortcut="S", on_click=advance, args=(word_id,))


# ---------------------------------------------------------------- Writing practice


def new_cluster():
    with review.get_conn() as conn:
        st.session_state.cluster = practice.pick_cluster(
            conn, n=st.session_state.kept_size
        )
    st.session_state.feedback = None
    st.session_state.answer = st.session_state.kept_answer = ""


def practice_page():
    st.title("Writing practice")
    st.caption(f"由 {llm.MODEL} 批改")
    # 換頁時 Streamlit 會清掉 widget 的值，所以另外留一份，回來時還原
    keep = st.session_state
    keep.kept_size = keep.get("size") or keep.get("kept_size", 5)
    keep.kept_answer = keep.get("answer", keep.get("kept_answer", ""))
    keep.size, keep.answer = keep.kept_size, keep.kept_answer
    if "cluster" not in keep:
        new_cluster()

    with st.container(horizontal=True, vertical_alignment="bottom"):
        # 刻意不接 on_change：換組會清空寫作，只有按「換一組」才做
        st.segmented_control("一組幾個字", [3, 5, 10], key="size", required=True)
        st.button("換一組", on_click=new_cluster)

    cluster = st.session_state.cluster
    if not cluster:
        st.info("字庫裡還沒有算好向量的字，先去加幾個字。")
        return
    with st.container(border=True):
        for _, word, definition in cluster:
            st.markdown(f"**{word}**  \n{definition}")

    mode = st.radio(
        "練習方式",
        list(practice.MODES),
        format_func={"s": "每個字造一句", "p": "全部寫成一段"}.get,
        horizontal=True,
    )
    st.text_area("你的寫作（英文）", key="answer", height=180)
    answer = st.session_state.answer.strip()
    prompt = practice.build_grade_prompt(cluster, mode, answer)
    with st.container(horizontal=True):
        grade = st.button("批改", type="primary")
        with st.popover("看批改 prompt", width="content"):
            st.caption("按「批改」時，會把下面這段完整送給模型。")
            st.code(prompt, language=None, wrap_lines=True, height=360)
    if grade:
        if not answer:
            st.warning("先寫點東西再批改。")
            return
        st.session_state.feedback = None
        st.subheader("批改")
        placeholder = st.empty()
        with placeholder.container():
            waiting.panel("Qwen 正在讀你的句子", "reading", "grade", switch=False)

        def reply():
            for text in llm.stream(prompt):
                placeholder.empty()  # 第一個字出來就收起動畫
                yield text

        try:
            if not llm.is_claude():
                models.release(embed.MODEL)
            st.session_state.feedback = st.write_stream(reply())
        except Exception as e:
            st.error(f"批改失敗，確認 Ollama 有在執行：{e}")
        placeholder.empty()
    elif st.session_state.get("feedback"):
        st.subheader("批改")
        st.markdown(st.session_state.feedback)


# ---------------------------------------------------------------- 左下角的模型指示燈


@st.fragment(run_every=15)
def model_lights():
    try:
        now = models.loaded()
    except Exception:
        st.caption(":red[●] 連不上 Ollama")
        return
    for name in (llm.MODEL, embed.MODEL):
        if name.startswith("claude"):
            continue  # 走 API，不佔記憶體
        size = models.size_in(now, name)
        if size is None:
            st.caption(f":gray[○] {name}")
        else:
            st.caption(f":green[●] {name} · {size / 1e9:.0f} GB")


worker()  # 開程式就啟動背景工作，停在哪一頁都會繼續跑


def today_page():
    today.page(PAGES)


def _page(run, title, icon, path, **kw):
    return st.Page(run, title=title, icon=f":material/{icon}:", url_path=path, **kw)


SECTIONS = {
    "每天": [
        _page(today_page, "今天", "today", "today", default=True),
        _page(review_page, "複習", "school", "review"),
    ],
    "練習": [
        _page(drills.cloze_page, "填空", "keyboard", "cloze"),
        _page(drills.dictation_page, "聽寫", "hearing", "dictation"),
        _page(compare.page, "易混字", "compare_arrows", "compare"),
        _page(reading.page, "短文", "article", "reading"),
        _page(practice_page, "Writing practice", "edit", "practice"),
    ],
    "單字": [
        _page(add_page, "加字", "add", "add"),
        _page(library.page, "字庫", "menu_book", "library"),
    ],
    "設定": [_page(waiting.page, "等待動畫", "animation", "waiting")],
}
PAGES = {p.title: p for pages in SECTIONS.values() for p in pages}
page = st.navigation(SECTIONS, expanded=True)
with st.sidebar:
    st.html(
        """<style>
        [data-testid="stSidebarContent"] { display: flex; flex-direction: column; }
        [data-testid="stSidebarUserContent"] { margin-top: auto; padding-bottom: 1.5rem; }
        </style>"""
    )
    model_lights()
page.run()
