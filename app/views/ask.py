"""① 묻기 — 질문 → (AI 계획 루프 또는 입력 폼) → 계획 확인 (화면 설계 3장)."""

from __future__ import annotations

import time
from datetime import date, timedelta

import streamlit as st
from views import jobs, state, ui

from oreum.data import bundle, refs
from oreum.pipeline import (
    fetchable,
    hub_center_alt,
    hub_center_text,
    hub_dropped,
    hub_gap,
    hub_name,
    hub_over_quota,
    offline_check,
    plan_summary,
    pre_event_days,
)
from oreum.plan.check import EFFECT_KINDS, analyzable, biz_matches, plan_check
from oreum.plan.form import FOCUSES, FormError, draft_from_form, rain_default
from oreum.plan.loop import PlanSession
from oreum.plan.mask import mask_numbers
from oreum.plan.notes import plan_notes
from oreum.report import messages as msg
from oreum.schema.common import MAX_TARGETS
from oreum.schema.plan import DimFilter
from oreum.spec import filter_columns, get_spec, load_spec, metric_label, series, series_name

ss = st.session_state

# AI가 꺼져 있을 때 «추천»을 누르면 폼에 채우는 사례 (이름은 msg.FORM_EXAMPLES·ASK_EXAMPLES와 같음)
PRESETS = {
    "방어축제": ("hub:583", "pop_visit", "single", ["대정읍"], date(2024, 11, 28), date(2024, 12, 1)),
    "애월 외식업 현황": ("center:1-19", "pos_amt", "status", ["애월읍"], date(2025, 1, 1), date(2025, 6, 30)),
    "애월 추석 연휴": ("hub:583", "pop_visit", "single", ["애월읍"], date(2024, 9, 14), date(2024, 9, 18)),
    # 방어축제가 둘이라 같은 것으로 보였음 (2026-11-17 사용자). 전년 대비까지 온전히 나오는 기간으로 고름
    "연동 외국인 관광객": (
        "hub:589-all",
        "pop_visit_fs",
        "status",
        ["성산읍"],
        date(2026, 7, 1),
        date(2026, 8, 31),
    ),
    "성산읍 방문 현황": ("hub:583", "pop_visit", "status", ["성산읍"], date(2026, 1, 1), date(2026, 6, 30)),
}


FILTER_NAMES_SHOWN = 5  # 조건에 잡히는 업종 이름을 몇 개까지 보일지 (넘으면 «… 등 N개»)


def _metric_labels() -> dict[str, tuple]:
    """폼의 «데이터 · 지표» 목록. 읍면동끼리 견줄 수 있는 데이터만 (2026-11-05 화면 점검: 169개 → 56개),
    바로 되는 내장 허브 데이터와 센터 CSV가 필요한 데이터를 앞에 표시합니다."""
    out = {}
    seen: set[str] = set()
    for d in load_spec():
        if not d.metrics or not analyzable(d):
            continue
        # 판(_v01·_v02)은 한 줄: 고른 날짜에 맞는 판을 계획이 알아서 씀 (oreum.spec.series, 2026-11-09).
        # 예전엔 판마다 한 줄이라 판 경계에 걸친 기간을 고를 수 없었음
        members = series(d.id)
        if members[0].id in seen:
            continue
        seen.add(members[0].id)
        tag = msg.FORM_TAG_READY if d.source == "hub" else msg.FORM_TAG_CENTER
        name = series_name(d)
        if len(members) > 1:
            name = f"{name} ({members[0].available_from or '?'}~{members[-1].available_to or ''})"
        for m in members[-1].metrics:
            out[f"{tag} {name}: {metric_label(members[-1].id, m)}"] = (members[-1], m)
    return out


def _fill_form(ds_id, metric, kind, regions, start, end, starts=None, rain=None) -> None:
    """폼 칸을 채웁니다 (추천 사례, «계획 고치기», AI가 넘긴 초안). 폼이 그려지기 전에만 부릅니다."""
    family = {d.id for d in series(ds_id)}  # 다른 판 id로 와도 같은 줄 (계획 고치기·AI 초안)
    label = next((k for k, (d, m) in _metric_labels().items() if d.id in family and m == metric), None)
    if label is not None:
        ss.f_metric = label
    ss.f_kind = kind
    ss.f_regions = list(regions)
    if regions:
        ss.f_one = regions[0]
    ss.f_start, ss.f_end = start, end
    for r, s in (starts or {}).items():
        ss[f"st_{r}"] = s
    if rain is not None:
        ss.f_rain = rain


def _fill_from_draft(draft, *, with_question: bool = True) -> None:
    t = draft.targets
    start = min(x.start for x in t) if t else draft.fetch_range.start
    end = max(x.end for x in t) if t else draft.fetch_range.end
    starts = {x.emd_nm: x.start for x in t} if draft.kind == "staggered" else None
    _fill_form(draft.dataset_ids[0], draft.metric_id, draft.kind, [x.emd_nm for x in t], start, end,
               starts, draft.rain.use)  # fmt: skip
    if with_question:  # 질문 칸·영리 체크가 이미 그려진 실행에서는 바꿀 수 없음
        if not draft.question.startswith("("):
            # AI 계획의 질문은 숫자를 가린 글(AI에 보내는 것, 보고서 제목): 칸에는 사용자가 쓴 글을 그대로.
            # 전에는 «계획 고치기»를 누르면 칸의 글이 «… [수치] 들여서 …»로 바뀌었음 (2026-11-16)
            raw = ss.get("question_raw")
            mine = bool(raw) and draft.question.startswith(mask_numbers(raw))
            ss.question = raw if mine else draft.question
        # 계획의 값 그대로: 전에는 영리일 때만 맞추고 아닐 때는 그대로 두어, 영리 계획을 본 뒤 비영리 계획을
        # 불러와 «계획 고치기»를 하면 영리가 켜진 채 다시 나갔음
        ss.commercial = bool(draft.commercial)


def _use_example(label: str, text: str, fill: bool) -> None:
    """«추천» 버튼 (콜백이라 입력칸이 그려지기 전에 바뀜). AI가 없으면 폼도 그 사례로 채웁니다."""
    ss.question = text
    if fill and label in PRESETS:
        # 비 확인 칸도 사례의 기본값으로: 전에는 앞에서 쓰던 값이 남아, 꺼진 채로 «방어축제»를 누르면
        # 소개 화면의 예시(근거 강함)와 달리 «근거 약함»이 나왔음 (2026-11-17 사용자 제보)
        _fill_form(*PRESETS[label], rain=rain_default(get_spec(PRESETS[label][0]).period))
        ss.example = (label, text)  # 폼을 낼 때 이 사례에서 바뀌었는지 봄 (_changed_example)


def _changed_example(question: str, ds, metric: str, kind: str, regions: list[str], start, end) -> bool:
    """질문 칸은 추천 사례의 글 그대로인데 폼은 그 사례와 달라졌나.

    AI 없이 폼으로 분석하면 질문 글을 보고서 제목으로만 쓰는데, «애월 추석 연휴»를 고른 뒤 지역을 구좌읍으로
    바꾸면 제목은 «… 애월읍 방문객이 늘었나»인 채 구좌읍을 분석했음 (2026-11-17 사용자 제보).
    이때는 질문 대신 실제 계획 한 줄을 제목으로 씁니다 (재방문 코드로 연 계획과 같은 꼴).
    """
    label, text = ss.get("example") or (None, None)
    if label not in PRESETS or question.strip() != text:
        return False
    p_ds, p_metric, p_kind, p_regions, p_start, p_end = PRESETS[label]
    same = (
        p_ds in {d.id for d in series(ds.id)}
        and (p_metric, p_kind, p_start, p_end) == (metric, kind, start, end)
        and sorted(p_regions) == sorted(regions)
    )
    return not same


def _after_loop(res) -> None:
    ss.loop = res
    if res.status == "submitted":
        state.set_plan(res.draft, res.check)
    elif res.status == "form_mode":
        ss.form_mode = True
        if res.draft is not None:  # AI가 세우다 만 계획을 폼에 채워 이어서 고치게
            _fill_from_draft(res.draft, with_question=False)
        if ss.get("client") is not None:
            # 여기서 바로 그리면 작업이 끝나며 화면을 다시 그릴 때 사라져 한 번도 보이지 않았음
            # (2026-11-11 시험을 쓰다 확인). 남겨 두고 폼 위에 보임. 계획이 정해지면 지움 (views/state.py)
            ss.plan_fail = msg.plan_fail_text(res.reason, ss.session.rules.plan.max_seconds)


def _plan_job(job, box) -> None:
    """AI 계획 루프 한 번 (처음 질문 또는 되묻기 답). 여러 번 눌러도 AI 호출은 한 번입니다."""
    box.write(msg.JOB_PLAN_NOTE)
    # 되묻기 «직접 입력» 칸을 비움: 다음 되묻기에 앞 답이 남아 있었음 (2026-11-07 사용자 제보).
    # 계획을 세우는 동안엔 칸이 그려지지 않아서 여기서 지워도 됨
    ss.pop("ask_other", None)
    t0 = time.perf_counter()
    if job["answer"] is None:
        ss.said, ss.asked = (
            [job["question"]],
            [],
        )  # «AI가 정한 것»은 사용자가 쓴 글 전부로 찾음 (되묻기 답 포함)
        for k in ("ai_plan", "keep_filters"):
            ss.pop(k, None)
        ss.question_raw = job["question"]  # 가리기 전 글: «계획 고치기»에서 질문 칸에 되돌려 넣음
        _after_loop(ss.session.start(job["question"], job["purpose"]))
    else:
        ss.said = [*ss.get("said", []), job["answer"]]
        if ss.get("loop") is not None and ss.loop.ask is not None:  # 답한 되묻기 속 지역·날짜는 확인된 것
            ss.asked = [*ss.get("asked", []), ss.loop.ask.question]
        _after_loop(ss.session.answer(job["answer"]))
    # 실행 기록용 계획 세우기 시간 (되묻기에 답하며 여러 번 돌면 더함, 사용자가 답을 고르는 시간은 빼고)
    ss.plan_seconds = round(ss.get("plan_seconds", 0) + time.perf_counter() - t0, 2)


def ask_view(rules) -> None:
    if (n := ss.pop("leave_done", None)) is not None:  # 결과 화면 «이번 결과 지우기»를 마치고 옴
        st.toast(msg.LEAVE_DONE.format(n=n))
    if ss.pop("synthetic_off", False):  # «새 질문»·«이번 결과 지우기»가 가상 미리 보기를 껐음
        st.toast(msg.SYNTHETIC_TURNED_OFF)
    client = ss.get("client")
    if "question" not in ss:
        ss.question = ""
    # 키 없이 «계획 고치기»로 폼에 와 있다가 키를 넣으면 AI로 묻는 화면으로: 전에는 폼 모드가 «새 질문»을
    # 누를 때까지 남아, 키를 넣어도 입력 폼이 그대로였음 (2026-11-17 사용자 제보)
    if client is None:
        ss.form_keyless = True
    elif ss.pop("form_keyless", False) and not ss.get("plan_fail"):
        ss.pop("form_mode", None)
    ai = client is not None and not ss.get("form_mode")
    with ui.card():
        # 큰 제목 → 예시 단추 → 입력창 순서 (2026-11-15: 예시가 입력창 아래에 있어 눈에 늦게 들어왔음).
        # AI가 없으면 예시가 폼을 그 사례로 채움 (예전엔 질문 칸만 바뀌어 헷갈렸음)
        ui.ask_title(msg.CARD_ASK, msg.ASK_LEAD)
        examples = msg.ASK_EXAMPLES if ai else msg.FORM_EXAMPLES
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            st.markdown(f'<span class="or-hint">{msg.ASK_EXAMPLES_LABEL}</span>', unsafe_allow_html=True)
            for label, text in examples.items():
                st.button(label, key=f"ex_{label}", type="tertiary", on_click=_use_example,
                          args=(label, text, not ai))  # fmt: skip
        question = st.text_area(
            "질문", key="question", placeholder=msg.ASK_PLACEHOLDER, label_visibility="collapsed"
        )
        st.caption(msg.ASK_MASK_NOTE if ai else msg.ASK_EDIT_NOTE if client else msg.ASK_FORM_NOTE)
        # AI가 켜져 있는데 폼에 와 있을 때(계획 고치기, AI 오류) AI로 돌아가는 길: 전에는 «새 질문»뿐이라
        # 일시적인 AI 오류 뒤에도 질문을 다시 적어야 했음
        if client is not None and not ai and st.button(msg.ASK_BACK_TO_AI, key="back_to_ai", type="tertiary"):
            for k in ("form_mode", "plan_fail"):
                ss.pop(k, None)
            st.rerun()
        # 영리 여부(R등급 반출 안내)는 AI 질문·입력 폼 어느 길에서도 여기서 정함
        st.checkbox(msg.ASK_COMMERCIAL, key="commercial", help=msg.lines(msg.ASK_COMMERCIAL_HELP))
        # 단추는 질문 카드 안에 (카드 밖 아래에 따로 있어 한 묶음으로 보이지 않았음, 2026-11-15 사용자 제보).
        # 빈 칸이면 잠그지 않음: 글자를 치는 동안엔 값이 아직 안 넘어가 잠긴 버튼이 눌리지 않음
        go = ai and st.button(msg.ASK_BUTTON, type="primary", disabled=jobs.busy())

    if ai:
        busy = jobs.busy()
        if go:
            if not question.strip():
                st.warning(msg.ASK_EMPTY)
            else:
                # 인터넷 보충이 꺼져 있으면 내장 데이터로 분석할 수 없는 계획을 AI가 점검에서 보고 묻게
                # (보충을 켜도 허브에서 받지 않는 데이터가 있어 늘 붙이고, 점검이 데이터를 보고 가름)
                network = bool(ss.get("allow_network"))
                offline = offline_check(rules, network=network)
                commercial = bool(ss.get("commercial"))
                ss.session = PlanSession(
                    client, rules, extra_check=offline, commercial=commercial, offline=not network
                )
                purpose = msg.ASK_COMMERCIAL_AI if commercial else None
                jobs.start("plan", answer=None, question=question, purpose=purpose)
        loop = ss.get("loop")
        agent_log()
        if loop is not None and loop.status == "ask_user" and not busy:
            # 이름 붙인 상자: CSS가 질문 상자를 화면의 초록 계열로 입히고, 새로 뜨면 이 상자로 스크롤함
            with st.container(key="or_ask_box"):
                st.info(msg.plain(loop.ask.question))  # AI가 쓴 글 → 글자 그대로
                for i, opt in enumerate(loop.ask.options):
                    if st.button(msg.plain(opt), key=f"opt_{i}"):
                        jobs.start("plan", answer=opt)
                other = st.text_input(msg.ASK_OTHER, key="ask_other")
                if st.button(msg.ASK_OTHER_SEND) and other.strip():
                    jobs.start("plan", answer=other)
            # 되묻기는 «계획 세우기» 단추 아래에 생겨 화면 밖이라 못 봤음 (2026-11-16). 되묻기마다 한 번만
            # 스크롤 (같은 되묻기를 보는 동안 다시 그려져도 사용자가 올려 둔 자리를 건드리지 않음)
            ui.scroll_to("or_ask_box", once=f"{len(ss.get('said', []))}:{loop.ask.question}")
        jobs.run("plan", msg.JOB_PLAN, msg.JOB_PLAN_DONE, _plan_job)
        return
    if ss.get("plan_fail"):  # AI가 계획을 마치지 못한 까닭 (키, 인터넷, 한도 등)
        st.warning(ss.plan_fail)
    form_view(rules, question)


def _clamp(key: str, lo: date | None, hi: date | None) -> None:
    """날짜 칸 값이 고를 수 있는 범위 밖이면 끝으로 당김 (데이터를 바꾸면 범위가 달라짐)."""
    v = ss.get(key)
    if v is None:
        return
    if lo is not None and v < lo:
        ss[key] = lo
    if hi is not None and v > hi:
        ss[key] = hi


def form_view(rules, question: str) -> None:
    """입력 폼 (AI가 없거나 계획을 마치지 못했거나 «계획 고치기»). 제출하면 같은 plan_check를 거칩니다.

    칸마다 key가 있어 «계획 고치기»로 돌아오면 지금 계획 값이 채워집니다 (예전엔 기본값으로 돌아갔음).
    """
    st.subheader(msg.FORM_TITLE)
    labels = _metric_labels()
    if ss.get("f_metric") not in labels:
        ss.f_metric = next(
            (k for k, (d, m) in labels.items() if d.id == "hub:583" and m == "pop_visit"), next(iter(labels))
        )
    choice = st.selectbox(msg.FORM_METRIC, list(labels), key="f_metric", placeholder=msg.FORM_PICK)
    ds, metric = labels[choice]
    # 인터넷 보충을 끈 허브 데이터는 내장 기간 안에서만 됨 → 고를 수 있는 날짜와 «제주 전체»에 미리 표시
    # 허브에서 보충하지 않는 데이터(중국인 방문인구)는 보충을 켜도 내장 기간 안에서만
    fixed = ds.source == "hub" and not fetchable(metric)
    builtin_only = ds.source == "hub" and (fixed or not ss.get("allow_network"))
    cov = bundle.coverage(name=hub_name(metric)) if builtin_only else None

    def how(k: str) -> str:
        # 내장 데이터가 예년(직전 N년)까지 덮을 만큼 길면 «인터넷 보충 필요» 대신 «예년 자료가 있는 기간만»:
        # 내국인 유동인구를 2019년부터 넣은 뒤에도 «내장 데이터에 예년 자료 없음»이라고 했음 (2026-11-18)
        long_enough = cov is not None and (cov[1] - cov[0]).days >= 365 * (rules.anomaly.years + 1)
        need = msg.FORM_NEED_PAST if fixed or long_enough else msg.FORM_NEED_NET
        return msg.FORM_HOW_OPTIONS[k] + (need if k == "islandwide" and builtin_only else "")

    ss.setdefault("f_kind", "single")
    kind = st.radio(msg.FORM_HOW, list(msg.FORM_HOW_OPTIONS), format_func=how, key="f_kind")
    names = list(refs.emd()["emd_nm"])
    regions: list[str] = []
    if kind == "single":  # 한 곳은 하나만 고르는 칸 (여러 개 고르는 칸에 1곳 제한을 걸면 영어 안내가 뜸)
        if ss.get("f_one") not in names:
            ss.f_one = (ss.get("f_regions") or ["대정읍"])[0]
        regions = [st.selectbox(msg.FORM_WHERE_BY_KIND[kind], names, key="f_one", placeholder=msg.FORM_PICK)]
    elif kind != "islandwide":
        ss.setdefault("f_regions", ["대정읍"])
        regions = st.multiselect(
            msg.FORM_WHERE_BY_KIND[kind], names, key="f_regions", placeholder=msg.FORM_WHERE_HINT
        )
        # 고르는 자리에서 바로 알림: 전에는 «계획 확인»을 눌러야 알았음 (2026-11-17 사용자 제보).
        # 고를 때 막는 기능(max_selections)은 안내가 영어로 떠서 쓰지 않음
        if len(regions) > MAX_TARGETS:
            st.warning(
                msg.FORM_TOO_MANY.format(max=MAX_TARGETS, n=len(regions), over=len(regions) - MAX_TARGETS)
            )

    lo, hi = cov if cov else (None, None)
    st.write(msg.FORM_WHEN)
    if cov:
        days = pre_event_days(rules)
        note = (msg.FORM_RANGE_FIXED if fixed else msg.FORM_RANGE).format(start=cov[0], end=cov[1])
        for a, b in bundle.holes(name=hub_name(metric)) if fixed else []:
            note += msg.FORM_RANGE_HOLE.format(start=a, end=b)
        if kind in EFFECT_KINDS:
            note += msg.FORM_RANGE_EFFECT.format(effect_from=cov[0] + timedelta(days=days), days=days)
        st.caption(note)
    if ds.period == "M":
        st.caption(msg.FORM_MONTHLY)
    ss.setdefault("f_start", date(2024, 11, 28))
    ss.setdefault("f_end", date(2024, 12, 1))
    _clamp("f_start", lo, hi)
    _clamp("f_end", lo, hi)
    starts: dict[str, date | None] = {}
    if kind == "staggered":  # 지역별 시작일만 받음 (공통 시작일을 두면 모두 같은 날로 채워져 늘 막혔음)
        st.caption(msg.FORM_STAGGER_NOTE)
        cols = st.columns(max(1, min(len(regions), 4)))
        for i, r in enumerate(regions):
            ss.setdefault(f"st_{r}", None)
            _clamp(f"st_{r}", lo, hi)
            starts[r] = cols[i % len(cols)].date_input(
                msg.FORM_STAGGER_START.format(region=r), key=f"st_{r}", min_value=lo, max_value=hi
            )
        end = st.date_input(msg.FORM_END_ONLY, key="f_end", min_value=lo, max_value=hi)
        start = min((s for s in starts.values() if s), default=end)
    else:
        c1, c2 = st.columns(2)
        start = c1.date_input(msg.FORM_START, key="f_start", min_value=lo, max_value=hi)
        end = c2.date_input(msg.FORM_END, key="f_end", min_value=lo, max_value=hi)
    rain = False
    if ds.period == "D":  # 강수는 하루 단위 데이터만
        ss.setdefault("f_rain", rain_default(ds.period))  # AI 계획도 같은 함수로 켬 (oreum.plan.loop)
        rain = st.checkbox(msg.FORM_RAIN, key="f_rain", help=msg.lines(msg.FORM_RAIN_HELP))
    if st.button(msg.FORM_SUBMIT, type="primary"):
        empty = [r for r in regions if kind == "staggered" and starts.get(r) is None]
        if empty:
            st.error(msg.FORM_STAGGER_EMPTY.format(region=empty[0]))
            return
        targets = [
            {"emd_nm": r, "start": (starts.get(r) or start).isoformat(), "end": end.isoformat()}
            for r in regions
        ]
        island = kind == "islandwide"
        form = {
            "kind": kind,
            "metric_id": metric,
            "dataset_ids": [ds.id],
            "period": ds.period,
            "targets": [] if island else targets,
            "period_range": {"start": start.isoformat(), "end": end.isoformat()} if island else None,
            "direction": "two",
            "commercial": bool(ss.get("commercial")),
            "rain_use": rain,
            "focus": ss.get("keep_focus", "trend"),  # 맞지 않으면 draft_from_form이 추세로 둠
        }
        # «계획 고치기»로 왔으면 좁히기를 이어받음.
        # 폼에 좁히기 칸이 없어 다시 내면 말없이 사라졌음 (2026-11-08).
        # 데이터를 바꿨으면 칸이 맞지 않을 수 있어 빼고 확인 화면에서 알림
        kept_ds, kept = ss.get("keep_filters") or ([], [])
        if kept and kept_ds == [ds.id]:
            form["filters"] = [f.model_dump() for f in kept]
        title = question
        if _changed_example(question, ds, metric, kind, regions, start, end):
            title = ""  # 추천 사례의 질문인데 폼을 바꿨음: 제목은 질문 대신 실제 계획으로
        try:
            draft = draft_from_form(form, title or "(폼 입력)")
        except FormError as e:
            st.error(str(e))
            return
        if kept and kept_ds != [ds.id]:
            ss.filters_dropped = [f.contains for f in kept]
        ss.pop("keep_filters", None)
        ss.pop("keep_focus", None)
        state.set_plan(draft, plan_check(draft, rules))
        st.rerun()


def agent_log() -> None:
    """AI 계획 루프가 어떤 도구를 불러 무엇을 확인했는지 (화면 설계 2장 오른쪽 패널)."""
    loop = ss.get("loop")
    if loop is not None and loop.log:
        with st.expander(msg.AGENT_LOG):
            # AI가 넣은 검색어가 섞임. 줄마다 따로 그리면 사이가 벌어져 한 덩어리로 (2026-11-15)
            st.caption(msg.LINE_BREAK.join(msg.plain(line) for line in loop.log))


def _filter_box(draft, rules) -> None:
    """센터 데이터를 업종 등으로 좁히기 (계획 확인 화면).

    칸은 명세에서, 검색어는 사용자가 직접 적습니다 (파일 값은 보여 주지 않음).
    """
    dims = {c.en: c.ko for d in draft.dataset_ids for c in filter_columns(get_spec(d))}  # 업종 칸이 앞
    if not dims:
        return
    for f in draft.filters:
        st.write(msg.FILTER_ON.format(col=dims.get(f.column, f.column), word=f.contains))
        # 그 말로 실제로 잡히는 업종 이름 (업종 표가 있는 칸만): «카페»가 «빠/카페»를 잡는 것을 미리 알게
        names = biz_matches(f.column, f.contains)
        if names:
            shown = ", ".join(names[:FILTER_NAMES_SHOWN])
            if len(names) > FILTER_NAMES_SHOWN:
                shown = msg.FILTER_MATCHES_MORE.format(names=shown, n=len(names))
            st.caption(msg.md(msg.FILTER_MATCHES.format(names=shown)))  # 없으면 계획 점검의 안내가 알림
    # AI가 넣은 조건이면 알림: «카페 창업» 질문에 사용자가 넣지 않은 «카페»가 붙어 오해됐음 (2026-11-07)
    loop = ss.get("loop")
    by_ai = loop.draft.filters if loop is not None and loop.draft is not None else []
    if not by_ai and ss.get("ai_plan") is not None:
        by_ai = ss.ai_plan.filters
    if any(f in by_ai for f in draft.filters):
        st.caption(msg.FILTER_BY_AI)
    # 조건이 있으면 펼쳐 둠: 넣자마자 닫혀서 둘째 조건을 넣거나 빼려면 다시 펼쳐야 했음 (2026-11-16)
    with st.expander(msg.FILTER_TITLE, expanded=bool(draft.filters)):
        st.caption(msg.FILTER_NOTE)
        if ss.pop("filter_word_used", False):  # 넣은 말이 칸에 남아 있으면 같은 조건을 또 넣게 됨
            ss.filter_word = ""
        cols = list(dims)
        # 업종이 여럿이면 크게 나눈 칸(중분류)을 먼저: 예시 «한식»이 그 칸의 이름이라 그대로 넣어도 맞음
        # (2026-11-09 시군구가 기본이었음 → 소분류, 2026-11-16 소분류에 «한식»을 넣으면 16개가 빠져 중분류로)
        first = next((i for i, c in enumerate(cols) if "업종" in dims[c] and "중" in dims[c]), 0)

        def label(c: str) -> str:
            ex = msg.FILTER_EXAMPLES.get(c)
            return msg.FILTER_COLUMN_EX.format(col=dims[c], words=", ".join(ex)) if ex else dims[c]

        col = st.selectbox(
            msg.FILTER_COLUMN,
            cols,
            index=first,
            format_func=label,
            key="filter_col",
            placeholder=msg.FORM_PICK,
        )
        ex = msg.FILTER_EXAMPLES.get(col)
        hint = msg.FILTER_WORD_HINT.format(word=ex[0]) if ex else None
        word = st.text_input(msg.FILTER_WORD, key="filter_word", placeholder=hint)
        c1, c2 = st.columns(2)
        new = None
        full = len(draft.filters) >= 3  # 넷째를 넣으면 첫째가 말없이 빠지던 것 (2026-11-05 점검)
        if full:
            st.caption(msg.FILTER_MAX)
        if c1.button(msg.FILTER_ADD, disabled=full):
            if word.strip():
                new = [*draft.filters, DimFilter(column=col, contains=word.strip())]
                ss.filter_word_used = True
            else:
                st.warning(msg.FILTER_EMPTY)
        if draft.filters and c2.button(msg.FILTER_CLEAR):
            new = []
        if new is not None:
            d = draft.model_copy(update={"filters": new})
            state.set_plan(d, plan_check(d, rules), step=None)
            st.rerun()


def _focus_box(draft, check) -> None:
    """현황 보고서의 초점 고르기 (계획 확인 화면).
    AI가 질문을 보고 고른 값이 먼저 들어가 있고, 바꿀 수 있습니다.

    초점은 보고서의 첫 줄과 순서만 바꾸고 계획 점검에는 영향이 없어, 점검 결과는 그대로 둡니다.
    """
    if draft.kind != "status":
        return
    options = [f for f in FOCUSES if f != "where" or len(draft.targets) >= 2]  # 지역이 한 곳이면 비교 없음
    sig = _plan_key(draft)
    # 다른 계획이 오거나, 같은 계획이라도 초점이 이 칸이 아닌 길(지난 실행 다시 열기 등)로 바뀌었으면
    # 그 계획의 초점으로. focus_set은 이 칸이 마지막으로 본 계획의 초점
    changed = ss.get("focus_sig") != sig or ss.get("focus_set") != draft.focus
    if changed or ss.get("focus_pick") not in options:
        ss.focus_sig, ss.focus_pick = sig, draft.focus
    ss.focus_set = draft.focus
    pick = st.selectbox(
        msg.REVIEW_FOCUS,
        options,
        format_func=msg.FOCUS_TEXT.get,
        key="focus_pick",
        help=msg.lines(msg.REVIEW_FOCUS_HELP),
        placeholder=msg.FORM_PICK,  # 기본 자리 글은 영어 («Choose an option»)
    )
    loop = ss.get("loop")
    by_ai = loop.draft.focus if _by_ai_now(draft) else None
    if by_ai == draft.focus and by_ai != "trend":
        st.caption(msg.REVIEW_FOCUS_BY_AI.format(name=msg.FOCUS_NAME[by_ai]))
    if pick != draft.focus:
        ss.focus_set = pick
        state.set_plan(draft.model_copy(update={"focus": pick}), check, step=None)
        st.rerun()


def _when(draft) -> str:
    """사건(또는 보는) 기간. 지역마다 다르면 지역별로 (받을 기간은 아래 한 줄에 따로)."""
    spans = {(t.start, t.end) for t in draft.targets}
    if not spans:
        return f"{draft.fetch_range.start} ~ {draft.fetch_range.end}"
    if len(spans) == 1:
        a, b = next(iter(spans))
        return f"{a} ~ {b}"
    return "  \n".join(f"{t.emd_nm} {t.start} ~ {t.end}" for t in draft.targets)


def _plan_key(d) -> tuple:
    """같은 계획인가를 볼 값. 폼은 강수·영리·좁히기를 따로 받으므로 빼고, 질문은 가린 숫자로 견줌."""
    targets = tuple((t.emd_nm, t.start, t.end) for t in d.targets)
    return (d.kind, tuple(d.dataset_ids), d.metric_id, targets, d.fetch_range.start, d.fetch_range.end,
            mask_numbers(d.question).strip())  # fmt: skip


def _by_ai_now(draft) -> bool:
    """AI가 이번에 세워 낸 계획인가 (확인 화면에서 좁히기·초점만 바꾼 것까지).

    «AI가 정함» 표시와 결과 화면의 «AI가 한 일»(app/views/result.py의 _plan_by_ai)이 같은 기준을 씁니다.
    «계획 고치기»로 폼에 갔다 오면 AI의 기록(loop)이 없어 표시하지 않습니다. 전에는 확인 화면에만 표시가 남고
    결과 화면에는 없었음 (2026-11-17 검토).
    """
    loop = ss.get("loop")
    if loop is None or loop.status != "submitted" or loop.draft is None:
        return False
    skip = {"filters", "focus"}  # 확인 화면에서 바꿀 수 있는 것
    return loop.draft.model_dump(exclude=skip) == draft.model_dump(exclude=skip)


def _from_ai(draft) -> bool:
    """지금 계획이 AI가 세운 계획인가: AI가 제출한 그대로(확인 화면에서 좁히기만 바꾼 것까지)이거나,
    «계획 고치기»로 폼에 갔다가 값을 바꾸지 않고 다시 낸 것. 폼에서 값을 바꿨으면 사용자가 정한 것으로 봅니다.
    재방문 코드·지난 실행으로 세운 계획에는 «AI가 정한 것»을 띄우지 않습니다."""
    loop = ss.get("loop")
    same = loop is not None and loop.status == "submitted" and loop.draft is not None
    skip = {"filters", "focus"}  # 확인 화면에서 바꿀 수 있는 것
    if same and loop.draft.model_dump(exclude=skip) == draft.model_dump(exclude=skip):
        return True
    ai = ss.get("ai_plan")  # «계획 고치기»를 누를 때 남긴 AI 계획
    return ai is not None and _plan_key(ai) == _plan_key(draft)


def _ai_notes(draft) -> None:
    """AI가 질문에 없어서 정한 것 (oreum/plan/notes.py). 지금 계획으로 매번 다시 계산합니다."""
    if not _from_ai(draft):
        return
    moved = getattr(ss.get("loop"), "moved", None)  # 코드가 자료가 있는 최근 기간으로 당긴 현황 계획
    notes = plan_notes(draft, " ".join(ss.get("said", [])), " ".join(ss.get("asked", [])), moved)
    warn = [n.text for n in notes if n.level == "warn"]
    info = [n.text for n in notes if n.level == "info"]
    if warn:
        st.warning(msg.md(f"**{msg.NOTE_TITLE}**\n\n" + "\n".join(f"- {t}" for t in warn)))
    if info:  # 결과는 맞지만 생각과 다를 수 있는 것: 노란 안내가 너무 많아지지 않게 회색 작은 글씨
        st.caption(msg.md(" ".join([msg.NOTE_INFO_HEAD, *info])))


def review_view(rules) -> None:
    """계획 확인 카드. error가 있으면 진행 버튼을 막습니다."""
    draft, check = ss.draft, ss.check
    st.subheader(msg.REVIEW_TITLE)
    with ui.card(msg.CARD_PLAN):
        # 질문을 적지 않았으면 «(폼 입력)» 대신 계획 한 줄
        shown = plan_summary(draft) if draft.question.startswith("(") else draft.question
        st.markdown(f"**«{msg.plain(shown)}»**")
        names = ", ".join(series_name(get_spec(d)) for d in draft.dataset_ids)  # 판은 «판을 이어 붙임» 주의로
        where = ", ".join(t.emd_nm for t in draft.targets) or msg.FORM_ISLAND
        metric = metric_label(draft.dataset_ids[0], draft.metric_id)
        when = msg.CARD_PLAN_WHEN_EFFECT if draft.kind in EFFECT_KINDS else msg.CARD_PLAN_WHEN_STATUS
        # 세 칸으로 나누면 칸마다 한두 낱말뿐이라 눈이 좌우로 멀리 오갔음. 라벨 붙은 줄로 (2026-11-15)
        # AI가 세운 계획이면 줄마다 «AI가 정함» (AI 없이 폼으로 세운 계획과 눈으로 구별되게, 2026-11-17)
        by_ai = msg.AI_CHIP if _by_ai_now(draft) else None
        ui.glance(
            "",
            [
                (msg.GLANCE_HOW, msg.KIND_TEXT[draft.kind], by_ai),
                (msg.CARD_PLAN_WHAT, msg.CARD_PLAN_WHAT_LINE.format(names=names, metric=metric), by_ai),
                (msg.CARD_PLAN_WHERE, where, by_ai),
                (when, _when(draft), by_ai),
            ],
            label_width="4.6rem",
        )
        if check.files.manual:
            data = msg.DATA_CENTER.format(n=check.files.manual)
        elif check.hub_calls_needed:
            data = msg.DATA_HUB_FETCH.format(n=check.hub_calls_needed)
        else:
            data = msg.DATA_READY
        rng = msg.PLAN_RANGE.format(start=check.fetch_range.start, end=check.fetch_range.end)
        if check.fetch_windows:  # 제주 전체: 그 사이를 다 받는 것이 아니라 해마다 같은 기간만
            spans = ", ".join(f"{w.start} ~ {w.end}" for w in check.fetch_windows)
            rng = msg.PLAN_WINDOWS.format(spans=spans)
        cap = msg.CAP_LABEL.format(cap=msg.CAP_TEXT[check.expected.cap])
        lines = [data, cap]
        if draft.kind in EFFECT_KINDS and draft.period == "D":  # 강수 확인은 일 단위 효과 판정에만 씀
            on = draft.rain.use and draft.rain.source != "none"
            lines.append(msg.PLAN_RAIN.format(state=msg.PLAN_RAIN_ON if on else msg.PLAN_RAIN_OFF))
        st.caption(msg.md("  \n".join([*lines, rng])))
    # 날짜가 달로 묶이는 안내는 계획 점검(MONTHLY_ROUNDED·MONTHLY_SHORT_EVENT)이 냄.
    # AI도 같은 주의를 봄 (2026-11-09)
    if dropped := ss.pop("filters_dropped", None):
        st.warning(msg.FILTER_DROPPED.format(items=", ".join(f"«{w}»" for w in dropped)))
    _filter_box(draft, rules)
    draft, check = ss.draft, ss.check
    _focus_box(draft, check)
    _ai_notes(draft)
    can_fetch = fetchable(draft.metric_id)
    network = bool(ss.get("allow_network")) and can_fetch
    for p in check.problems:
        if p.code == "HUB_QUOTA" and not network:  # 보충을 껐으면 허브를 부르지 않으므로 한도 안내는 헷갈림
            continue
        (st.error if p.severity == "error" else st.warning)(msg.md(p.detail))
    # 보충을 켰어도 하루 한도를 넘으면 허브에서 받지 않으므로 끈 것과 같음:
    # 같은 판단으로 미리 막음 (2026-11-13)
    over = network and any(p.code == "HUB_QUOTA" for p in check.problems) and hub_over_quota(check)
    block, note = hub_gap(draft, check, rules) if (not network or over) else (None, None)
    if block:  # 분석 실행에서야 «덮지 않습니다»로 막히던 것을 여기서 미리 (2026-11-05 점검)
        alt = hub_center_text(hub_center_alt(draft, check))  # 같은 지표의 센터 CSV로는 되면 그 길도
        how = msg.HUB_GAP_QUOTA if over else (msg.HUB_GAP_NETWORK if can_fetch else msg.HUB_GAP_FIXED)
        st.error(msg.problem(" ".join(x for x in (block, alt, how) if x)))
    elif note:
        st.caption(msg.md(note))
    for n in [] if block else hub_dropped(draft, check):  # 기간 안의 빈 칸 (막힌 계획엔 군더더기라 뺌)
        st.caption(msg.md(n))
    agent_log()
    if ss.get("loop") is not None and ss.loop.revisions:
        st.caption(msg.ASK_LOOP_STATS.format(revisions=len(ss.loop.revisions), tools=ss.loop.tool_calls))
    # 단추 둘이 화면 양쪽에 떨어져 있었음. 나란히 붙임 (2026-11-15 사용자 제보)
    c1 = c2 = st.container(horizontal=True)
    if c1.button(msg.REVIEW_AGAIN):  # 지금 계획 값을 폼에 채워 돌아감 (예전엔 처음부터 다시 입력)
        if _from_ai(draft):
            ss.ai_plan = draft
        ss.keep_filters = (list(draft.dataset_ids), list(draft.filters))
        ss.keep_focus = draft.focus  # 폼에는 초점 칸이 없어, 다시 내면 추세로 돌아가던 것을 이어받음
        _fill_from_draft(draft)
        state.drop_plan()
        ss.form_mode, ss.step = True, "ask"
        st.rerun()
    if not check.ok or block:
        st.caption(msg.REVIEW_BLOCKED)
    # 받을 센터 파일이 없으면 «② 받기»에서 한 번 더 누르지 않고 바로 분석
    auto = not check.files.manual or bool(ss.get("synthetic"))
    go = msg.REVIEW_GO_RUN if auto else msg.REVIEW_GO
    if c2.button(go, type="primary", disabled=not check.ok or bool(block)):
        ss.step, ss.auto_run = "get", auto
        st.rerun()
