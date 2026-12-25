"""填空、聽寫兩頁：一輪 10 題，答錯的會排到最後再出一次。"""

import json

import streamlit as st

from ui.waiting import md
from widget_srs import drill, review, speech


@st.cache_data(max_entries=300, show_spinner=False)
def voice(text, slow=False):
    return speech.speak(text, slow)


def play(text, slow=False, autoplay=True):
    try:
        st.audio(voice(text, slow), autoplay=autoplay)
    except Exception as e:
        st.caption(f"沒辦法念出來：{e}")


def _focus(label):
    """換下一題時游標自動回到輸入框，可以整輪都不碰滑鼠。"""
    st.html(
        f"""<script>
        setTimeout(() => document.querySelector(
          'input[aria-label=' + JSON.stringify({json.dumps(label)}) + ']')?.focus(), 150);
        </script>""",
        unsafe_allow_javascript=True,
    )


def _begin(name, column):
    # 「再來一輪」時選項已經不在畫面上，沿用上一輪的
    last = st.session_state.get(name) or {}
    scope = st.session_state.get(f"{name}-scope") or last.get("scope", "學過的字")
    mode = st.session_state.get(f"{name}-mode") or last.get("mode", "單字")
    with review.get_conn() as conn:
        items = drill.pick(conn, column, 10, scope == "學過的字")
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
    if column == drill.DICTATION and s["mode"] == "整句":
        s["ok"] = all(ok for _, ok in drill.compare(typed, item["sentence"]))
        knew = drill.heard(typed, item["cut"])
    elif column == drill.DICTATION:
        s["ok"] = knew = drill.check(typed, item["word"], item["word"]) == "right"
    else:
        s["ok"] = knew = drill.check(typed, item["cut"][1], item["word"]) != "wrong"
    if item["word"] in s["missed"]:
        return  # 重練的題目不重複計分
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
    st.markdown(f"**{md(item['word'])}**　{md(item['ipa'])}")
    st.caption(md(item["definition"]))


def _wrong(s):
    text = f"你寫的是「{md(s['typed'])}」，" if s["typed"] else ""
    text += "這題等一下會再出現。"
    if s.get("sooner"):
        text += "複習也提前到明天。"
    st.error(text)


def _frame(name, column, title, intro, question, options=None):
    """兩頁共用的流程：開始 → 出題 → 看結果 → 下一題 → 總結。"""
    st.title(title)
    s = st.session_state.get(name)
    if s is None:
        st.write(intro)
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.segmented_control(
                "出題範圍",
                ["學過的字", "整個字庫"],
                default="學過的字",
                key=f"{name}-scope",
                required=True,
            )
            if options:
                options()
            st.button(
                "開始 10 題", type="primary", on_click=_begin, args=(name, column)
            )
        return
    if not s["total"]:
        st.info("還沒有學過的字。先到「複習」學幾個，或把出題範圍改成整個字庫。")
        st.button("返回", on_click=_stop, args=(name,))
        return
    if not s["items"]:
        st.success(f"完成。{s['total']} 題裡第一次就答對 {s['first_try']} 題。")
        if s["missed"]:
            st.write("這輪答錯過：" + "、".join(md(w) for w in s["missed"]))
        with st.container(horizontal=True):
            st.button("再來一輪", type="primary", on_click=_begin, args=(name, column))
            st.button("結束", on_click=_stop, args=(name,))
        return

    item, left = s["items"][0], len(s["items"])
    done = s["total"] - left
    st.progress(done / s["total"], f"剩 {left} 題")
    question(s, item)
    if s["typed"] is None:
        label = "你的答案"
        with st.form(f"{name}-form-{s['turn']}", border=False):
            st.text_input(label, key=f"{name}-input-{s['turn']}", autocomplete="off")
            with st.container(horizontal=True):
                st.form_submit_button(
                    "送出", type="primary", on_click=_submit, args=(name, column)
                )
                st.form_submit_button(
                    "不知道", on_click=_submit, args=(name, column, True)
                )
        _focus(label)
    else:
        st.button(
            "下一題",
            type="primary",
            shortcut="Enter",
            on_click=_next,
            args=(name,),
        )
    st.button("結束這一輪", type="tertiary", on_click=_stop, args=(name,))


# ---------------------------------------------------------------- 填空


def _cloze_question(s, item):
    before, answer, after = item["cut"]
    with st.container(border=True):
        if s["typed"] is None:
            st.subheader(f"{md(before)}＿＿＿＿{md(after)}", anchor=False)
            st.caption(md(drill.mask(item["word"], item["definition"])))
            if s["hint"]:
                st.markdown(f"提示：**{md(answer[0])}** 開頭，共 {len(answer)} 個字元")
            else:
                st.button("給提示", on_click=_set, args=("cloze", "hint", True))
            return
        _answer_card(item)
    if not s["ok"]:
        _wrong(s)
    elif drill.check(s["typed"], answer, item["word"]) == "form":
        st.warning(f"字對了，但這句要用 **{md(answer)}** 這個詞形。")
    else:
        st.success("答對了。")
    play(item["sentence"])


def cloze_page():
    _frame(
        "cloze",
        drill.CLOZE,
        "填空",
        "看例句和中文解釋，自己把英文字拼出來。複習練的是看英文想意思，這裡練反方向。",
        _cloze_question,
    )


# ---------------------------------------------------------------- 聽寫


def _dictation_question(s, item):
    target = item["sentence"] if s["mode"] == "整句" else item["word"]
    with st.container(border=True):
        play(target, s["slow"])
        if s["typed"] is None:
            with st.container(horizontal=True):
                st.button(
                    "正常速度" if s["slow"] else "放慢",
                    on_click=_set,
                    args=("dictation", "slow", not s["slow"]),
                )
            return
        if s["mode"] == "整句":
            st.markdown(
                " ".join(
                    md(w) if ok else f":red[**{md(w)}**]"
                    for w, ok in drill.compare(s["typed"], target)
                )
            )
            if not s["ok"]:
                st.caption("紅字是漏掉或寫錯的。")
            st.divider()
        _answer_card(item)
    if s["ok"]:
        st.success("全對。")
    else:
        _wrong(s)


def dictation_page():
    if not speech.available():
        st.title("聽寫")
        st.info("聽寫用的是 macOS 內建的語音，這台電腦沒有。")
        return

    def mode():
        st.segmented_control(
            "聽什麼",
            ["單字", "整句"],
            default="單字",
            key="dictation-mode",
            required=True,
        )

    _frame(
        "dictation",
        drill.DICTATION,
        "聽寫",
        "聽英文，把聽到的打出來。整句會逐字比對，標出漏掉或寫錯的地方。",
        _dictation_question,
        mode,
    )
