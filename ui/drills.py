"""Fill in the blank and Dictation: rounds of 10; missed ones come back at the end."""

import json

import streamlit as st

from ui.waiting import count, md
from widget_srs import drill, review, speech


@st.cache_data(max_entries=300, show_spinner=False)
def voice(text, slow=False):
    return speech.speak(text, slow)


def play(text, slow=False, autoplay=True):
    try:
        st.audio(voice(text, slow), autoplay=autoplay)
    except Exception as e:
        st.caption(f"Cannot play the audio: {e}")


def _focus(label):
    """Put the cursor back in the box for each question, so no mouse is needed."""
    st.html(
        f"""<script>
        setTimeout(() => document.querySelector(
          'input[aria-label=' + JSON.stringify({json.dumps(label)}) + ']')?.focus(), 150);
        </script>""",
        unsafe_allow_javascript=True,
    )


def _begin(name, column):
    # on "Another round" the options are off screen, so reuse the last ones
    last = st.session_state.get(name) or {}
    scope = st.session_state.get(f"{name}-scope") or last.get("scope", "Learned words")
    mode = st.session_state.get(f"{name}-mode") or last.get("mode", "Word")
    with review.get_conn() as conn:
        items = drill.pick(conn, column, 10, scope == "Learned words")
    st.session_state[name] = {
        "scope": scope,
        "mode": mode,
        "items": items,
        "total": len(items),
        "first_try": 0,
        "missed": [],
        "turn": 0,
        "typed": None,
        "hint": False,
        "slow": False,
    }


def _submit(name, column, give_up=False):
    s = st.session_state[name]
    if s["typed"] is not None:
        return
    item = s["items"][0]
    typed = "" if give_up else st.session_state[f"{name}-input-{s['turn']}"].strip()
    if not typed and not give_up:
        return
    s.update(typed=typed, sooner=False)
    if column == drill.DICTATION and s["mode"] == "Sentence":
        s["ok"] = all(ok for _, ok in drill.compare(typed, item["sentence"]))
        knew = drill.heard(typed, item["cut"])
    elif column == drill.DICTATION:
        s["ok"] = knew = drill.check(typed, item["word"], item["word"]) == "right"
    else:
        s["ok"] = knew = drill.check(typed, item["cut"][1], item["word"]) != "wrong"
    if item["word"] in s["missed"]:
        return  # a repeated question is not counted twice
    with review.get_conn() as conn:
        s["sooner"] = drill.record(conn, item["id"], column, knew)
    if s["ok"]:
        s["first_try"] += 1
    else:
        s["missed"].append(item["word"])


def _next(name):
    s = st.session_state[name]
    if s["typed"] is None:
        return
    item = s["items"].pop(0)
    if not s["ok"]:
        s["items"].append(item)
    s.update(turn=s["turn"] + 1, typed=None, hint=False, slow=False)


def _set(name, key, value):
    st.session_state[name][key] = value


def _stop(name):
    st.session_state.pop(name, None)


def _answer_card(item):
    before, answer, after = item["cut"]
    st.markdown(f"{md(before)}:primary[**{md(answer)}**]{md(after)}")
    st.markdown(f"**{md(item['word'])}** {md(item['ipa'])}")
    st.caption(md(item["definition"]))


def _wrong(s):
    text = f"You wrote “{md(s['typed'])}”. " if s["typed"] else ""
    text += "This one comes back later in the round."
    if s.get("sooner"):
        text += " Its review moved up to tomorrow."
    st.error(text)


def _frame(name, column, title, intro, question, options=None):
    """Flow shared by both pages: start, question, result, next, summary."""
    st.title(title)
    s = st.session_state.get(name)
    if s is None:
        st.write(intro)
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.segmented_control(
                "Words from",
                ["Learned words", "Whole library"],
                default="Learned words",
                key=f"{name}-scope",
                required=True,
            )
            if options:
                options()
            st.button(
                "Start 10 questions",
                type="primary",
                on_click=_begin,
                args=(name, column),
            )
        return
    if not s["total"]:
        st.info(
            "No learned words yet. Learn a few in Review, or choose the whole library."
        )
        st.button("Back", on_click=_stop, args=(name,))
        return
    if not s["items"]:
        st.success(f"Done. {s['first_try']} of {s['total']} right on the first try.")
        if s["missed"]:
            st.write("Missed this round: " + ", ".join(md(w) for w in s["missed"]))
        with st.container(horizontal=True):
            st.button(
                "Another round", type="primary", on_click=_begin, args=(name, column)
            )
            st.button("Finish", on_click=_stop, args=(name,))
        return

    item, left = s["items"][0], len(s["items"])
    done = s["total"] - left
    st.progress(done / s["total"], f"{left} left")
    question(s, item)
    if s["typed"] is None:
        label = "Your answer"
        with st.form(f"{name}-form-{s['turn']}", border=False):
            st.text_input(label, key=f"{name}-input-{s['turn']}", autocomplete="off")
            with st.container(horizontal=True):
                st.form_submit_button(
                    "Check", type="primary", on_click=_submit, args=(name, column)
                )
                st.form_submit_button(
                    "I don't know", on_click=_submit, args=(name, column, True)
                )
        _focus(label)
    else:
        st.button(
            "Next",
            type="primary",
            shortcut="Enter",
            on_click=_next,
            args=(name,),
        )
    st.button("End this round", type="tertiary", on_click=_stop, args=(name,))


# ---------------------------------------------------------------- Fill in the blank


def _cloze_question(s, item):
    before, answer, after = item["cut"]
    with st.container(border=True):
        if s["typed"] is None:
            st.subheader(f"{md(before + '____' + after)}", anchor=False)
            st.caption(md(drill.mask(item["word"], item["definition"])))
            if s["hint"]:
                st.markdown(
                    f"Starts with **{md(answer[0])}**, {count(len(answer), 'character')}"
                )
            else:
                st.button("Hint", on_click=_set, args=("cloze", "hint", True))
            return
        _answer_card(item)
    if not s["ok"]:
        _wrong(s)
    elif drill.check(s["typed"], answer, item["word"]) == "form":
        st.warning(f"Right word, but this sentence needs the form **{md(answer)}**.")
    else:
        st.success("Correct.")
    play(item["sentence"])


def cloze_page():
    _frame(
        "cloze",
        drill.CLOZE,
        "Fill in the blank",
        "Read the example and the definition, then spell the word. Review goes from word to meaning; this is the other direction.",
        _cloze_question,
    )


# ---------------------------------------------------------------- Dictation


def _dictation_question(s, item):
    target = item["sentence"] if s["mode"] == "Sentence" else item["word"]
    with st.container(border=True):
        play(target, s["slow"])
        if s["typed"] is None:
            with st.container(horizontal=True):
                st.button(
                    "Normal speed" if s["slow"] else "Slower",
                    on_click=_set,
                    args=("dictation", "slow", not s["slow"]),
                )
            return
        if s["mode"] == "Sentence":
            st.markdown(
                " ".join(
                    md(w) if ok else f":red[**{md(w)}**]"
                    for w, ok in drill.compare(s["typed"], target)
                )
            )
            if not s["ok"]:
                st.caption("Red words are missing or wrong.")
            st.divider()
        _answer_card(item)
    if s["ok"]:
        st.success("All correct.")
    else:
        _wrong(s)


def dictation_page():
    if not speech.available():
        st.title("Dictation")
        st.info(
            "Dictation uses the voice built into macOS, which this computer does not have."
        )
        return

    def mode():
        st.segmented_control(
            "Listen to",
            ["Word", "Sentence"],
            default="Word",
            key="dictation-mode",
            required=True,
        )

    _frame(
        "dictation",
        drill.DICTATION,
        "Dictation",
        "Listen and type what you hear. Sentences are checked word by word, and missing or wrong words are marked.",
        _dictation_question,
        mode,
    )
