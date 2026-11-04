"""Streamlit 진입점. 실행: uv run streamlit run app/main.py --server.address 127.0.0.1

화면은 ① 묻기(ask → review) → ② 받기(get) → ③ 받아 가기(result). 상태는 st.session_state.step.
"""

import streamlit as st
from views.ask import ask_view, review_view
from views.result import get_view, result_view

from oreum import __version__
from oreum.data import bundle
from oreum.llm import make_client
from oreum.report import messages as msg
from oreum.report.revisit import RevisitCodeError, decode
from oreum.rules import default_rules

st.set_page_config(page_title=msg.APP_TITLE, page_icon="⛰️", layout="wide")
rules = default_rules()
ss = st.session_state
ss.setdefault("step", "ask")

STEP_INDEX = {"ask": 0, "review": 0, "get": 1, "result": 2}


def header() -> None:
    st.title(f"⛰️ {msg.APP_TITLE}")
    st.caption(msg.APP_SUBTITLE)
    now = STEP_INDEX[ss.step]
    st.write(" → ".join(f"**{s}**" if i == now else s for i, s in enumerate(msg.STEPS)))
    cov = bundle.coverage()
    period = msg.DATA_PERIOD.format(start=cov[0], end=cov[1]) if cov else msg.DATA_NONE
    st.caption(f"{period} · {msg.AI_ON if make_client() else msg.AI_OFF}")


def sidebar() -> None:
    with st.sidebar:
        if st.button(msg.NEW_QUESTION):
            for k in list(ss.keys()):
                if k != "synthetic":
                    del ss[k]
            st.rerun()
        st.subheader(msg.SIDEBAR_REVISIT)
        code = st.text_input(msg.SIDEBAR_REVISIT, label_visibility="collapsed", placeholder="XXXX-XXXX-…")
        if code:
            try:
                plan = decode(code)
                st.caption(f"{plan.kind} · {plan.dataset_id} · {plan.start} · 길이 {plan.length}")
            except RevisitCodeError as e:
                st.error(str(e))
        st.subheader(msg.SETTINGS)
        st.toggle(msg.SETTING_SYNTHETIC, key="synthetic", help=msg.SETTING_SYNTHETIC_HELP)


header()
sidebar()
if ss.step == "ask":
    ask_view(rules)
elif ss.step == "review":
    review_view(rules)
elif ss.step == "get":
    get_view(rules)
else:
    result_view(rules)
st.divider()
st.caption(f"{msg.FOOTER_DATA_STAYS} · 앱 {__version__} · 규칙 v{rules.version} ({rules.hash})")
