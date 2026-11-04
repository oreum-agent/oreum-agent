"""Streamlit 진입점. 실행: uv run streamlit run app/main.py --server.address 127.0.0.1

화면은 ① 묻기(ask → review) → ② 받기(get) → ③ 받아 가기(result). 상태는 st.session_state.step.
"""

import streamlit as st
from views.ask import ask_view, review_view
from views.result import get_view, result_view

from oreum import __version__
from oreum.config import mask_key, read_env, write_env
from oreum.data import bundle
from oreum.llm import KEY_OF, default_model, make_client, model_options, provider_of
from oreum.pipeline import clear_runs, draft_from_revisit
from oreum.plan.check import plan_check
from oreum.report import messages as msg
from oreum.report.revisit import RevisitCodeError, decode
from oreum.rules import default_rules
from oreum.spec import get_spec

st.set_page_config(page_title=msg.APP_TITLE, page_icon="⛰️", layout="wide")
ss = st.session_state
ss.setdefault("step", "ask")
rules = default_rules()
# 설정에서 고른 모델. 고르지 않았으면 키가 있는 회사의 모델 (판정 규칙이 아니라 규칙 해시에는 들어가지 않음)
model = ss.get("model") or default_model(rules.llm.model)
if model != rules.llm.model:
    rules = rules.model_copy(update={"llm": rules.llm.model_copy(update={"model": model})})
ss.client = make_client(provider_of(model))

STEP_INDEX = {"ask": 0, "review": 0, "get": 1, "result": 2}


def header() -> None:
    st.title(f"⛰️ {msg.APP_TITLE}")
    st.caption(msg.APP_SUBTITLE)
    now = STEP_INDEX[ss.step]
    st.write(" → ".join(f"**{s}**" if i == now else s for i, s in enumerate(msg.STEPS)))
    cov = bundle.coverage()
    period = msg.DATA_PERIOD.format(start=cov[0], end=cov[1]) if cov else msg.DATA_NONE
    ai = msg.AI_ON.format(name=model_options().get(model, {}).get("name", model)) if ss.client else msg.AI_OFF
    st.caption(f"{period} · {ai}")


def sidebar() -> None:
    with st.sidebar:
        if st.button(msg.NEW_QUESTION):
            for k in list(ss.keys()):
                if k not in ("synthetic", "intro_seen"):
                    del ss[k]
            st.rerun()
        st.subheader(msg.SIDEBAR_REVISIT)
        code = st.text_input(msg.SIDEBAR_REVISIT, label_visibility="collapsed", placeholder="XXXX-XXXX-…")
        if code:
            try:
                plan = decode(code)
            except RevisitCodeError as e:
                st.error(str(e))
            else:
                spec = get_spec(plan.dataset_id)
                unit = "일" if spec.period == "D" else "개월"
                kind = msg.KIND_SHORT[plan.kind]
                st.caption(
                    msg.REVISIT_PREVIEW.format(
                        kind=kind, data=spec.name_ko, start=plan.start, length=plan.length, unit=unit
                    )
                )
                if st.button(msg.SIDEBAR_REVISIT_GO):
                    draft = draft_from_revisit(plan)
                    ss.draft, ss.check, ss.step = draft, plan_check(draft, rules), "review"
                    ss.bundle_pref = plan.bundle
                    st.toast(msg.REVISIT_LOADED)
                    st.rerun()
        st.subheader(msg.SETTINGS)
        st.toggle(msg.SETTING_SYNTHETIC, key="synthetic", help=msg.SETTING_SYNTHETIC_HELP)
        st.toggle(msg.SETTING_NETWORK, key="allow_network", help=msg.SETTING_NETWORK_HELP)
        for provider, label in msg.SETTING_AI_KEYS.items():
            name = KEY_OF[provider]
            st.caption(f"{label} · " + msg.SETTING_AI_KEY_SAVED.format(masked=mask_key(read_env(name))))
            key = st.text_input(label, type="password", key=f"key_{provider}", label_visibility="collapsed")
            if key and st.button(msg.SETTING_AI_KEY_SAVE, key=f"save_{provider}"):
                write_env(name, key)
                st.success(msg.SETTING_AI_KEY_DONE)
        options = model_options()
        models = list(options)
        default = default_model(default_rules().llm.model)
        st.selectbox(
            msg.SETTING_MODEL,
            models,
            index=models.index(default) if default in models else 0,
            format_func=lambda m: msg.SETTING_MODEL_OPTION.format(**options[m]),
            key="model",
        )
        with st.expander(msg.CLEAR_RUNS):
            st.caption(msg.CLEAR_RUNS_CONFIRM)
            if st.button(msg.CLEAR_RUNS_GO):
                st.success(msg.CLEAR_RUNS_DONE.format(n=clear_runs()))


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
