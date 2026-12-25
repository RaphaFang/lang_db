"""Entry point of the app: Review, Add words and Writing practice; other pages are in ui/.

Run: streamlit run app.py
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


# ---------------------------------------------------------------- Add words


def queue_words():
    words = [w.strip() for w in st.session_state.new_words.splitlines() if w.strip()]
    with review.get_conn() as conn:
        known = add_words.existing_words(conn, words)
    worker().submit([w for w in words if w.lower() not in known])
    st.session_state.new_words = ""
    if known:
        st.toast("Already in the library: " + ", ".join(sorted(known)))


def save_draft(draft_id):
    f = {
        k: st.session_state[f"{draft_id}-{k}"].strip()
        for k in add_words.Card.model_fields
    }
    if not f["word"]:
        st.toast("The word cannot be empty.", icon=":material/error:")
        return
    f["synonyms"], f["antonyms"] = split_list(f["synonyms"]), split_list(f["antonyms"])
    with review.get_conn() as conn:
        inserted = add_words.insert(conn, [add_words.Card(**f)])
    if not inserted:
        st.toast(
            f"“{f['word']}” is already in the library, so it was not saved.",
            icon=":material/error:",
        )
        return
    worker().remove(draft_id)
    st.toast(f"Saved “{f['word']}”", icon=":material/check:")


def release_model(name):
    try:
        freed = models.release(name)
    except Exception as e:
        st.toast(f"Cannot reach Ollama: {e}", icon=":material/error:")
        return
    st.toast(f"Released {name}" if freed else f"{name} was not in memory")


def progress_mark():
    """Changes when a card is written, vectors finish, or something fails."""
    w = worker()
    settled = sum(d["status"] in (jobs.READY, jobs.ERROR) for d in w.snapshot())
    return settled, w.writing(), w.embed_busy()


def refresh_if_changed():
    if progress_mark() != st.session_state.mark:
        st.rerun()  # redraw the whole page to show the new results


def writing_status():
    refresh_if_changed()
    drafts = worker().snapshot()
    if not any(d["status"] in (jobs.WORKING, jobs.QUEUED) for d in drafts):
        return
    done = sum(d["status"] in (jobs.READY, jobs.ERROR) for d in drafts)
    now = next((d["input"] for d in drafts if d["status"] == jobs.WORKING), None)
    waiting.panel(
        f"Writing “{waiting.md(now)}”, {done + 1} of {len(drafts)}"
        if now
        else "Getting ready",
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
        waiting.panel(f"Computing {done} / {total or '…'}", "vector", "embed")
        st.progress(done / total if total else 0.0)
    elif w.embed_wanted:
        st.info("Starts when the cards are written.", icon=":material/hourglass_top:")


def live(draw, busy):
    """Refresh this part every 2 seconds while busy, never when idle."""
    st.fragment(draw, run_every=2 if busy else None)()


def draft_editor(d):
    i, c = d["id"], d["card"]
    with st.form(
        i, enter_to_submit=False
    ):  # Enter also picks a word in a Chinese input method; do not save on it
        if c["word"].lower() != d["input"].lower():
            st.caption(f"You typed “{d['input']}”; the spelling was corrected.")
        left, right = st.columns(2)
        left.text_input("Word", c["word"], key=f"{i}-word")
        right.text_input("Pronunciation", c["pronunciation"], key=f"{i}-pronunciation")
        st.text_area("Definition", c["definition"], key=f"{i}-definition")
        st.text_area(
            "Everyday example",
            c["daily_sentence"],
            key=f"{i}-daily_sentence",
            height=68,
        )
        st.text_area(
            "Academic example",
            c["academic_sentence"],
            key=f"{i}-academic_sentence",
            height=68,
        )
        left, right = st.columns(2)
        left.text_input("Synonyms", ", ".join(c["synonyms"]), key=f"{i}-synonyms")
        right.text_input("Antonyms", ", ".join(c["antonyms"]), key=f"{i}-antonyms")
        with st.container(horizontal=True):
            st.form_submit_button(
                "Save to library", type="primary", on_click=save_draft, args=(i,)
            )
            st.form_submit_button("Write again", on_click=worker().retry, args=(i,))
            st.form_submit_button("Discard", on_click=worker().remove, args=(i,))


def write_step(busy):
    st.subheader("1. Write cards", anchor=False)
    st.caption(llm.MODEL)
    st.text_area(
        "Words or phrases to learn, one per line",
        key="new_words",
        placeholder="serendipity\nbite the bullet",
    )
    with st.container(horizontal=True):
        st.button("Write cards", type="primary", on_click=queue_words)
        if not llm.is_claude():
            st.button(
                "Release model",
                key="release-llm",
                disabled=busy,
                on_click=release_model,
                args=(llm.MODEL,),
            )
    live(writing_status, busy)


def embed_step(busy, waiting):
    st.subheader("2. Compute vectors", anchor=False)
    st.caption(embed.MODEL)
    if waiting:
        names = ", ".join(w for _, w in waiting[:10])
        more = f" and {len(waiting) - 10} more" if len(waiting) > 10 else ""
        st.write(f"No vector yet: {names}{more}")
    else:
        st.write(
            "Every word in the library has a vector. Come back after saving new cards."
        )
    with st.container(horizontal=True):
        st.button(
            "Compute vectors",
            type="primary",
            disabled=busy or not waiting,
            on_click=worker().request_embeddings,
        )
        st.button(
            "Release model",
            key="release-embed",
            disabled=busy,
            on_click=release_model,
            args=(embed.MODEL,),
        )
    live(embed_status, busy)
    if worker().embed_error:
        st.error(
            f"Not finished. Press Compute vectors to try again: {worker().embed_error}"
        )


def card_results():
    drafts = [d for d in worker().snapshot() if d["status"] in (jobs.READY, jobs.ERROR)]
    if not drafts:
        st.caption(
            "Finished cards appear here. Edit them, then save them to the library."
        )
    for d in drafts:
        if d["status"] == jobs.READY:
            draft_editor(d)
            continue
        i = d["id"]
        st.error(f"Could not write “{d['input']}”: {d['error']}")
        with st.container(horizontal=True):
            st.button("Try again", key=f"retry-{i}", on_click=worker().retry, args=(i,))
            st.button("Discard", key=f"drop-{i}", on_click=worker().remove, args=(i,))


def vector_results(conn):
    done = worker().embedded[:50]
    if not done:
        st.caption(
            "Words with new vectors are listed here, next to the 5 closest words in the library."
        )
        return
    st.table(
        [
            {
                "Word": word,
                "Closest words": ", ".join(w for w, _ in embed.similar(conn, i)),
            }
            for i, word in done
        ]
    )


def add_page():
    st.title("Add words")
    st.session_state.mark = progress_mark()
    _, writing, embedding = st.session_state.mark
    with review.get_conn() as conn:
        left, right = st.columns(2)
        with left.container(border=True, height="stretch"):
            write_step(writing)
        with right.container(border=True, height="stretch"):
            embed_step(embedding, embed.missing(conn))
        cards, vectors = st.tabs(["Cards", "Vectors"])
        with cards:
            card_results()
        with vectors:
            vector_results(conn)


# ---------------------------------------------------------------- Review

RATINGS = {1: "Again", 2: "Hard", 3: "Good", 4: "Easy"}


def days(n):
    if n < 60:
        return waiting.count(n, "day")
    return f"{n / 30:.0f} months" if n < 365 else f"{n / 365:.1f} years"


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
    # a double click arrives again with the previous card's id; ignore it
    if s["pos"] >= len(s["ids"]) or s["ids"][s["pos"]] != word_id:
        return
    if rating:
        with review.get_conn() as conn:
            out = review.apply_review(conn, word_id, rating)
        s["done"] += 1
        st.toast(f"{RATINGS[rating]}. Next review in {days(out['interval'])}.")
    s["pos"] += 1
    s["shown"] = False


def review_page():
    st.title("Review")
    if "review" not in st.session_state:
        start_review()
    s = st.session_state.review
    total = len(s["ids"])
    if s["pos"] >= total:
        if total:
            st.success(
                f"Round finished. You reviewed {waiting.count(s['done'], 'word')}."
            )
        else:
            st.info("Nothing left to review today.")
        st.button("Refresh", on_click=start_review)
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
            st.badge("New")
        st.header(word, anchor=False)
        if ipa:
            st.caption(ipa)
        if speech.available() and st.button(
            "Listen", icon=":material/volume_up:", shortcut="P", key=f"say-{word_id}"
        ):
            drills.play(word)
        if s["shown"]:
            st.write(definition)
            for sentence in sentences or []:
                st.markdown(f"- {sentence}")
            relations = relations or {}
            for label, words in (
                ("Synonyms", relations.get("synonyms")),
                ("Antonyms", relations.get("antonyms")),
                ("Similar", [w for w, _ in near]),
            ):
                if words:
                    st.caption(f"{label}: {', '.join(words)}")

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
            st.button("Show answer", type="primary", shortcut="Space", on_click=reveal)
            st.button("Skip", shortcut="S", on_click=advance, args=(word_id,))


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
    st.caption(f"Graded by {llm.MODEL}")
    # Streamlit drops widget values on a page change, so keep a copy and restore it
    keep = st.session_state
    keep.kept_size = keep.get("size") or keep.get("kept_size", 5)
    keep.kept_answer = keep.get("answer", keep.get("kept_answer", ""))
    keep.size, keep.answer = keep.kept_size, keep.kept_answer
    if "cluster" not in keep:
        new_cluster()

    with st.container(horizontal=True, vertical_alignment="bottom"):
        # no on_change on purpose: a new set clears the text, so only the button does it
        st.segmented_control("Words per set", [3, 5, 10], key="size", required=True)
        st.button("New set", on_click=new_cluster)

    cluster = st.session_state.cluster
    if not cluster:
        st.info("No word in the library has a vector yet. Add a few words first.")
        return
    with st.container(border=True):
        for _, word, definition in cluster:
            st.markdown(f"**{word}**  \n{definition}")

    mode = st.radio(
        "Exercise",
        list(practice.MODES),
        format_func={
            "s": "One sentence per word",
            "p": "One paragraph with all words",
        }.get,
        horizontal=True,
    )
    st.text_area("Your writing (English)", key="answer", height=180)
    answer = st.session_state.answer.strip()
    prompt = practice.build_grade_prompt(cluster, mode, answer)
    with st.container(horizontal=True):
        grade = st.button("Grade", type="primary")
        with st.popover("Show grading prompt", width="content"):
            st.caption("Grade sends exactly this text to the model.")
            st.code(prompt, language=None, wrap_lines=True, height=360)
    if grade:
        if not answer:
            st.warning("Write something first.")
            return
        st.session_state.feedback = None
        st.subheader("Feedback")
        placeholder = st.empty()
        with placeholder.container():
            waiting.panel(
                "Qwen is reading your writing", "reading", "grade", switch=False
            )

        def reply():
            for text in llm.stream(prompt):
                placeholder.empty()  # hide the animation once the first text arrives
                yield text

        try:
            if not llm.is_claude():
                models.release(embed.MODEL)
            st.session_state.feedback = st.write_stream(reply())
        except Exception as e:
            st.error(f"Grading failed. Check that Ollama is running: {e}")
        placeholder.empty()
    elif st.session_state.get("feedback"):
        st.subheader("Feedback")
        st.markdown(st.session_state.feedback)


# ---------------------------------------------------------------- Model lights, bottom left


@st.fragment(run_every=15)
def model_lights():
    try:
        now = models.loaded()
    except Exception:
        st.caption(":red[●] Cannot reach Ollama")
        return
    for name in (llm.MODEL, embed.MODEL):
        if name.startswith("claude"):
            continue  # uses the API, takes no local memory
        size = models.size_in(now, name)
        if size is None:
            st.caption(f":gray[○] {name}")
        else:
            st.caption(f":green[●] {name} · {size / 1e9:.0f} GB")


worker()  # start the background worker; it keeps running on every page


def today_page():
    today.page(PAGES)


def _page(run, title, icon, path, **kw):
    return st.Page(run, title=title, icon=f":material/{icon}:", url_path=path, **kw)


SECTIONS = {
    "Daily": [
        _page(today_page, "Today", "today", "today", default=True),
        _page(review_page, "Review", "school", "review"),
    ],
    "Practice": [
        _page(drills.cloze_page, "Fill in the blank", "keyboard", "cloze"),
        _page(drills.dictation_page, "Dictation", "hearing", "dictation"),
        _page(compare.page, "Similar words", "compare_arrows", "compare"),
        _page(reading.page, "Reading", "article", "reading"),
        _page(practice_page, "Writing practice", "edit", "practice"),
    ],
    "Words": [
        _page(add_page, "Add words", "add", "add"),
        _page(library.page, "Library", "menu_book", "library"),
    ],
    "Settings": [_page(waiting.page, "Waiting animation", "animation", "waiting")],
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
