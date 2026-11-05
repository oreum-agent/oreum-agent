"""① 묻기 — 질문 → (AI 계획 루프 또는 입력 폼) → 계획 확인 (화면 설계 3장)."""

from __future__ import annotations

from datetime import date

import streamlit as st
from views import jobs, ui

from oreum.data import bundle, refs
from oreum.pipeline import hub_gap
from oreum.plan.check import plan_check
from oreum.plan.form import FormError, draft_from_form
from oreum.plan.loop import PlanSession
from oreum.report import messages as msg
from oreum.schema.plan import DimFilter
from oreum.spec import get_spec, load_spec, metric_label

ss = st.session_state


def _set_plan(draft, check) -> None:
    ss.draft, ss.check, ss.step = draft, check, "review"


def _after_loop(res) -> None:
    ss.loop = res
    if res.status == "submitted":
        _set_plan(res.draft, res.check)
    elif res.status == "form_mode":
        ss.form_mode = True
        if res.draft is not None:
            ss.form_seed = res.draft
        if ss.get("client") is not None:
            st.warning(msg.ASK_FORM_FALLBACK)


def _plan_job(job, box) -> None:
    """AI 계획 루프 한 번 (처음 질문 또는 되묻기 답). 여러 번 눌러도 AI 호출은 한 번입니다."""
    box.write(msg.JOB_PLAN_NOTE)
    if job["answer"] is None:
        _after_loop(ss.session.start(job["question"], job["purpose"]))
    else:
        _after_loop(ss.session.answer(job["answer"]))


def _intro() -> None:
    """처음 실행 안내 (화면 설계 7장). «알겠습니다»를 누르면 이번 실행 동안 숨깁니다."""
    if ss.get("intro_seen"):
        return
    with st.container(border=True):
        st.markdown(f"**{msg.INTRO_TITLE}**")
        for col, (step, text) in zip(st.columns(len(msg.INTRO_STEPS)), msg.INTRO_STEPS, strict=True):
            col.markdown(f"**{step}**  \n{text}")
        st.caption(msg.INTRO_NOTE)
        if st.button(msg.INTRO_OK, key="intro_ok"):
            ss.intro_seen = True
            st.rerun()


def ask_view(rules) -> None:
    client = ss.get("client")
    _intro()
    if "question" not in ss:
        ss.question = ""
    with ui.card(msg.CARD_ASK):
        cols = st.columns(len(msg.ASK_EXAMPLES))
        for col, (label, text) in zip(cols, msg.ASK_EXAMPLES.items(), strict=True):
            if col.button(label, key=f"ex_{label}", type="tertiary"):
                ss.question = text
        question = st.text_area(
            "질문", key="question", placeholder=msg.ASK_PLACEHOLDER, label_visibility="collapsed"
        )
        st.caption(msg.ASK_MASK_NOTE)
        with st.expander(msg.ASK_PURPOSE):
            st.radio(
                msg.ASK_PURPOSE,
                msg.ASK_PURPOSES,
                key="purpose",
                horizontal=True,
                label_visibility="collapsed",
            )

    if client is not None and not ss.get("form_mode"):
        busy = jobs.busy()
        if st.button(msg.ASK_BUTTON, type="primary", disabled=not question.strip() or busy):
            ss.session = PlanSession(client, rules)
            jobs.start("plan", answer=None, question=question, purpose=ss.get("purpose"))
        loop = ss.get("loop")
        agent_log()
        if loop is not None and loop.status == "ask_user" and not busy:
            st.info(msg.md(loop.ask.question))
            for i, opt in enumerate(loop.ask.options):
                if st.button(opt, key=f"opt_{i}"):
                    jobs.start("plan", answer=opt)
            other = st.text_input(msg.ASK_OTHER, key="ask_other")
            if other and st.button("보내기"):
                jobs.start("plan", answer=other)
        jobs.run("plan", msg.JOB_PLAN, msg.JOB_PLAN_DONE, _plan_job)
        return
    form_view(rules, question)


def form_view(rules, question: str) -> None:
    """입력 폼 (AI가 없거나 계획을 마치지 못했을 때). 제출하면 같은 plan_check를 거칩니다."""
    st.subheader(msg.FORM_TITLE)
    specs = [d for d in load_spec() if d.metrics]
    labels = {f"{d.name_ko} — {m}": (d, m) for d in specs for m in d.metrics}
    default = next(
        (i for i, k in enumerate(labels) if k.endswith("pop_visit") and "hub" in labels[k][0].id), 0
    )
    choice = st.selectbox(msg.FORM_METRIC, list(labels), index=default)
    ds, metric = labels[choice]
    kind = st.radio(
        msg.FORM_HOW, list(msg.FORM_HOW_OPTIONS), format_func=msg.FORM_HOW_OPTIONS.get, horizontal=True
    )
    names = list(refs.emd()["emd_nm"])
    island = kind == "islandwide"
    regions = (
        []
        if island
        else st.multiselect(
            msg.FORM_WHERE, names, default=["대정읍"], max_selections=4, placeholder=msg.FORM_WHERE_HINT
        )
    )
    st.write(msg.FORM_WHEN)
    c1, c2 = st.columns(2)
    start = c1.date_input("시작일", value=date(2024, 11, 28))
    end = c2.date_input("종료일", value=date(2024, 12, 1))
    starts = {}
    if kind == "staggered":
        for r in regions:
            starts[r] = st.date_input(f"{r} 시작일", value=start, key=f"st_{r}")
    rain = st.checkbox(
        "비 온 날 민감도 보기 (기상청 강수, 일 단위 효과 판정)", value=bundle.rain_coverage() is not None
    )
    commercial = st.checkbox("영리 목적 (가게 홍보 등)", value=ss.get("purpose") == msg.ASK_PURPOSES[2])
    if st.button(msg.FORM_SUBMIT, type="primary"):
        targets = [
            {"emd_nm": r, "start": (starts.get(r) or start).isoformat(), "end": end.isoformat()}
            for r in regions
        ]
        form = {
            "kind": kind,
            "metric_id": metric,
            "dataset_ids": [ds.id],
            "period": ds.period,
            "targets": targets,
            "period_range": {"start": start.isoformat(), "end": end.isoformat()} if island else None,
            "direction": "two",
            "commercial": commercial,
            "rain_use": rain,
        }
        try:
            draft = draft_from_form(form, question or "(폼 입력)")
        except FormError as e:
            st.error(str(e))
            return
        _set_plan(draft, plan_check(draft, rules))
        st.rerun()


def agent_log() -> None:
    """AI 계획 루프가 어떤 도구를 불러 무엇을 확인했는지 (화면 설계 2장 오른쪽 패널)."""
    loop = ss.get("loop")
    if loop is not None and loop.log:
        with st.expander(msg.AGENT_LOG):
            for line in loop.log:
                st.caption(msg.md(line))


def _filter_box(draft, rules) -> None:
    """센터 데이터를 업종 등으로 거르기 (계획 확인 화면).

    칸은 명세에서, 검색어는 사용자가 직접 적습니다 (파일 값은 보여 주지 않음).
    """
    dims = {
        c.en: c.ko
        for d in draft.dataset_ids
        if get_spec(d).source == "center"
        for c in get_spec(d).columns
        if c.role == "dim" and not c.en.endswith("_cd")
    }
    if not dims:
        return
    for f in draft.filters:
        st.write(msg.FILTER_ON.format(col=dims.get(f.column, f.column), word=f.contains))
    with st.expander(msg.FILTER_TITLE):
        st.caption(msg.FILTER_NOTE)
        cols = list(dims)  # 업종(소분류)을 먼저 — 시군구명 같은 칸은 거르기에 거의 안 씀
        first = next((i for i, c in enumerate(cols) if "업종" in dims[c] and "소" in dims[c]), 0)
        col = st.selectbox(msg.FILTER_COLUMN, cols, index=first, format_func=dims.get, key="filter_col")
        word = st.text_input(msg.FILTER_WORD, key="filter_word", placeholder=msg.FILTER_WORD_HINT)
        c1, c2 = st.columns(2)
        new = None
        full = len(draft.filters) >= 3  # 넷째를 넣으면 첫째가 말없이 빠지던 것 (2026-11-05 점검)
        if full:
            st.caption(msg.FILTER_MAX)
        if c1.button(msg.FILTER_ADD, disabled=not word.strip() or full):
            new = [*draft.filters, DimFilter(column=col, contains=word.strip())]
        if draft.filters and c2.button(msg.FILTER_CLEAR):
            new = []
        if new is not None:
            d = draft.model_copy(update={"filters": new})
            ss.draft, ss.check = d, plan_check(d, rules)
            st.rerun()


def review_view(rules) -> None:
    """계획 확인 카드. error가 있으면 진행 버튼을 막습니다."""
    draft, check = ss.draft, ss.check
    st.subheader(msg.REVIEW_TITLE)
    with ui.card(msg.CARD_PLAN):
        st.caption(msg.md(f"«{draft.question}» · {msg.KIND_TEXT[draft.kind]}"))
        names = ", ".join(get_spec(d).name_ko for d in draft.dataset_ids)
        where = ", ".join(f"{t.emd_nm} ({t.start}~{t.end})" for t in draft.targets) or msg.FORM_ISLAND
        c1, c2, c3 = st.columns(3)
        metric = metric_label(draft.dataset_ids[0], draft.metric_id)
        rng = f"받을 기간 {check.fetch_range.start} ~ {check.fetch_range.end}"
        c1.markdown(f"**{msg.CARD_PLAN_WHAT}**  \n{names}  \n지표 {metric}")
        c2.markdown(msg.md(f"**{msg.CARD_PLAN_WHERE}**  \n{where}"))
        c3.markdown(msg.md(f"**{msg.CARD_PLAN_WHEN}**  \n{rng}"))
        st.caption(
            f"파일: {msg.FILES_TEXT.format(auto=check.files.auto, manual=check.files.manual)} · "
            f"예상: {msg.CAP_TEXT[check.expected.cap]}"
        )
    _filter_box(draft, rules)
    draft, check = ss.draft, ss.check
    network = bool(ss.get("allow_network"))
    for p in check.problems:
        if p.code == "HUB_QUOTA" and not network:  # 보충을 껐으면 허브를 부르지 않으므로 한도 안내는 헷갈림
            continue
        (st.error if p.severity == "error" else st.warning)(msg.md(p.detail))
    block, note = (None, None) if network else hub_gap(draft, check, rules)
    if block:  # 분석 실행에서야 «덮지 않습니다»로 막히던 것을 여기서 미리 (2026-11-05 점검)
        st.error(msg.md(f"{block} {msg.HUB_GAP_NETWORK}"))
    elif note:
        st.caption(msg.md(note))
    agent_log()
    if ss.get("loop") is not None and ss.loop.revisions:
        st.caption(f"AI가 계획을 {len(ss.loop.revisions)}번 고쳤습니다 · 도구 {ss.loop.tool_calls}번 사용")
    c1, c2 = st.columns([1, 1])
    if c1.button(msg.REVIEW_AGAIN):
        for k in ("draft", "check", "loop", "session", "form_mode"):
            ss.pop(k, None)
        ss.step = "ask"
        st.rerun()
    if not check.ok or block:
        st.caption(msg.REVIEW_BLOCKED)
    if c2.button(msg.REVIEW_GO, type="primary", disabled=not check.ok or bool(block)):
        ss.step = "get"
        st.rerun()
