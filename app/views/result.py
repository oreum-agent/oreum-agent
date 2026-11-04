"""② 받기와 ③ 받아 가기 (화면 설계 4·5장)."""

from __future__ import annotations

import streamlit as st

from oreum.data import bundle
from oreum.pipeline import NotReady, analyze, finish
from oreum.report import messages as msg
from oreum.report.revisit import format_code

ss = st.session_state


def get_view(rules) -> None:
    draft, check = ss.draft, ss.check
    st.subheader(msg.GET_TITLE)
    cov = bundle.coverage()
    if ss.get("synthetic"):
        st.info(msg.SYNTHETIC_ON)
    elif cov:
        st.write(msg.GET_HUB_OK.format(start=cov[0], end=cov[1]))
    if check.files.manual:
        st.warning(msg.GET_CENTER_TODO.format(n=check.files.manual))
    st.caption(msg.GET_STEPS)
    if st.button(msg.GET_RUN, type="primary"):
        try:
            with st.spinner("분석하는 중입니다"):
                ss.analysis = analyze(draft, check, rules, synthetic=bool(ss.get("synthetic")))
        except NotReady as e:
            st.error(f"{msg.ERROR_TITLE}: {e}")
            return
        ss.step = "result"
        st.rerun()


def _verdict_card(effect) -> None:
    icon, text = msg.VERDICT_BADGE[effect.verdict]
    st.markdown(f"## {icon} {text}")
    if effect.verdict == "undecidable":
        from oreum.report.render import REASON_KO

        for r in effect.undecidable_reasons:
            st.write(f"- {REASON_KO[r]}")
    c1, c2, c3 = st.columns(3)
    if effect.effect_pct is not None:
        c1.metric(msg.TILE_EFFECT, f"{effect.effect_pct:+.1f}%")
    if effect.p is not None:
        k = max(1, round(effect.p * (effect.n_placebo + 1)))
        c2.metric(msg.TILE_CHANCE, msg.TILE_CHANCE_VALUE.format(n=effect.n_placebo + 1, k=k))
    c3.metric(msg.TILE_REGIONS, f"{len(effect.comparison)}곳")
    checks = []
    if effect.pretrend is not None:
        checks.append(f"{msg.CHECK_PRETREND}: {'✓' if effect.pretrend.passed else '✗'}")
    checks.append(f"{msg.CHECK_RAIN}: {msg.RAIN_TEXT[effect.rain.status]}")
    checks.append(f"{msg.CHECK_ROUTE}: {msg.ROUTE_TEXT[effect.route]}")
    st.write(" · ".join(checks))
    for line in effect.limitations:
        st.caption(f"⚠ {line}")
    with st.expander(msg.DETAIL):
        st.write(f"p = {effect.p} · z = {effect.z} · 가짜 사건 N = {effect.n_placebo}")
        st.write("비교 지역: " + ", ".join(f"{c.emd_nm}({c.corr})" for c in effect.comparison))
        if effect.downgrades:
            st.write("판정을 내린 이유: " + ", ".join(effect.downgrades))


def result_view(rules) -> None:
    a = ss.analysis
    if a.synthetic:
        st.info(msg.SYNTHETIC_ON)
    for err in a.errors:
        st.error(f"{msg.ERROR_TITLE}: {err}")
    if a.effect is not None:
        _verdict_card(a.effect)
    s = a.status
    if s is not None:
        st.subheader(msg.STATUS_TITLE)
        c1, c2 = st.columns(2)
        if s.total_growth_pct is not None:
            c1.metric("전년 같은 기간 대비", f"{s.total_growth_pct:+.1f}%")
        if s.rank is not None:
            c2.metric("43곳 중 순위", f"{s.rank.value}위")
    if a.anomaly is not None:
        st.write(a.anomaly.wording)
    st.subheader(msg.LIMITS_TITLE)
    for line in msg.LIMITS_ALWAYS:
        st.caption(line)

    choice = "A"
    if a.grade == "R":
        choice = st.radio(
            msg.BUNDLE_TOGGLE, list(msg.BUNDLE_OPTIONS), format_func=msg.BUNDLE_OPTIONS.get, horizontal=True
        )
        st.caption(msg.BUNDLE_NOTE)
    if st.button("보고서 만들기", type="primary"):
        loop = ss.get("loop")
        ss.render, ss.code = finish(
            a, rules, bundle_choice=choice, llm_calls=loop.llm_calls if loop else None
        )
    render = ss.get("render")
    if render is not None:
        if render.gate.passed:
            st.success(msg.GATE_PASSED)
            if render.files:
                st.write(
                    msg.FILES_SAVED.format(
                        path=render.files[0].parent.parent
                        if render.files[0].parent.name in ("figures", "tables")
                        else render.files[0].parent
                    )
                )
        else:
            st.error(f"{msg.GATE_BLOCKED}: {render.gate.label}")
        st.subheader(msg.REVISIT_TITLE)
        st.code(format_code(ss.code), language=None)
        st.caption(msg.REVISIT_NOTE)
