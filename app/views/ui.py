"""화면 공통 부품 (차분한 흰 바탕 + 강조색 하나, 카드 제목은 질문형).

HTML을 직접 쓰는 곳은 여기뿐입니다. 사용자가 적은 글은 모두 escape해서 넣습니다.
"""

from __future__ import annotations

from contextlib import contextmanager
from html import escape

import streamlit as st

from oreum.report import messages as msg

ACCENT = "#0F6E56"
# 판정별 (글자, 바탕) — 강함 초록, 약함 주황, 없음 회색, 판단 불가 빨강
VERDICT_COLOR = {
    "strong": ("#085041", "#E1F5EE"),
    "weak": ("#854F0B", "#FAEEDA"),
    "none": ("#5F5E5A", "#F1EFE8"),
    "undecidable": ("#A32D2D", "#FCEBEB"),
}
DOT = {"strong": "#1D9E75", "weak": "#BA7517", "none": "#888780", "undecidable": "#E24B4A"}

CSS = """
<style>
/* 글자 크기 단계 (2026-11-06 디자인 점검): 앱 이름 1.5 > 화면 제목 1.2 > 결론 1.15 > 카드 제목 1.02 > 본문 */
.block-container {max-width: 1080px; padding-top: 2.2rem;}
/* 좁은 화면: 사이드바 단추에 머리말이 가리지 않게 */
@media (max-width: 640px) {.block-container {padding-top: 4.2rem;}}
h1, h2, h3 {font-weight: 600 !important; letter-spacing: -0.01em;}
[data-testid="stMain"] h3 {font-size: 1.2rem !important;}
[data-testid="stMetric"] {background: #F6F7F5; border-radius: 0.5rem; padding: 0.8rem 1rem;}
[data-testid="stMetricLabel"] p {color: #5F635F; font-size: 0.85rem;}
[data-testid="stMetricValue"] {font-size: 1.3rem; font-weight: 600;}
[data-testid="stMetricValue"] div {white-space: normal; overflow: visible; line-height: 1.25;}
.stButton button[kind="tertiary"] {border: 1px solid #E3E5E1; border-radius: 999px; padding: 2px 14px;
                                    background: #F6F7F5; font-size: 0.85rem; min-height: 0;}
.stButton button[kind="tertiary"]:hover {border-color: #0F6E56; color: #0F6E56;}
[data-testid="stSidebar"] h3 {font-size: 0.95rem; color: #5F635F;}
.or-head {display: flex; align-items: center; gap: 12px; margin-bottom: 0.4rem;}
.or-logo {width: 40px; height: 40px; border-radius: 10px; background: #0F6E56;
          display: flex; align-items: center; justify-content: center;}
.or-title {font-size: 1.5rem; font-weight: 600; line-height: 1.2; margin: 0;}
.or-sub {font-size: 0.85rem; color: #5F635F; margin: 0;}
.or-steps {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px;
           margin: 0.6rem 0 0.2rem;}
.or-step i {display: block; height: 4px; border-radius: 2px; background: #E3E5E1;}
.or-step span {display: block; font-size: 0.8rem; color: #6B6F6A; margin-top: 6px;}
.or-step.done i {background: #9FE1CB;} .or-step.done span {color: #5F635F;}
.or-step.now i {background: #0F6E56;} .or-step.now span {color: #0F6E56; font-weight: 600;}
.or-card-title {font-size: 1.02rem; font-weight: 600; margin: 0 0 0.3rem;}
.or-badge {display: inline-block; font-size: 0.85rem; font-weight: 600; padding: 3px 12px;
           border-radius: 999px; margin-right: 10px;}
.or-verdict {display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin: 0.2rem 0 0.6rem;}
.or-verdict b {font-size: 1.15rem; font-weight: 600; line-height: 1.4;}
/* 입력칸 아래 Streamlit 영어 안내(«Press Enter to apply» 등)는 통째로 가림 */
[data-testid="InputInstructions"] {display: none;}
/* 표·그림에 마우스를 올리면 뜨는 도구 단추(«Download as CSV», «Search», «Fullscreen» 등)는 설명이 영어이고
   CSS로 바꿀 수 없어 통째로 가림. 조회표는 화면의 내려받기 단추로 받음 (2026-11-12) */
[data-testid="stElementToolbar"] {display: none;}
.or-hint {font-size: 0.85rem; color: #5F635F; margin-right: 2px;}
.st-key-or_hero {background: #F2F7F5; border-radius: 0.75rem; padding: 1.1rem 1.25rem;}
.st-key-or_hero [data-testid="stMetric"] {background: #FFFFFF;}
.st-key-or_quiet {padding: 0.2rem 0.1rem;}
.or-progress {height: 6px; border-radius: 3px; background: #E3E5E1; overflow: hidden; margin: 4px 0 8px;}
.or-progress i {display: block; height: 100%; background: #0F6E56;}
/* 파일 끌어다 놓기 칸의 Streamlit 영어 문구(«Upload», «1GB per file • CSV»)를 한국어로 (2026-11-08) */
[data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"]
  [data-testid="stMarkdownContainer"] p {font-size: 0;}
[data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"]
  [data-testid="stMarkdownContainer"] p::after {content: "파일 고르기"; font-size: 0.9rem;}
[data-testid="stFileUploaderDropzoneInstructions"] {font-size: 0;}
[data-testid="stFileUploaderDropzoneInstructions"] * {display: none;}
[data-testid="stFileUploaderDropzoneInstructions"]::after
  {content: "파일 하나당 1GB까지 · CSV"; font-size: 0.8rem; color: #5F635F;}
/* 키보드 Tab을 누르면 왼쪽 위에 뜨는 Streamlit 영어 링크 «Skip to main content»를 한국어로
   (2026-11-10 패키지 점검 ①) */
[data-testid="stSkipToContent"] {font-size: 0;}
[data-testid="stSkipToContent"]::after {content: "본문으로 건너뛰기"; font-size: 0.9rem;}
/* «오름 사용법» 버튼은 머리글 오른쪽 끝 */
.st-key-help {margin-left: auto;}
/* «다 그렸음» 표시(ready())는 자리를 차지하지 않게. 첫 화면 가림막은 packaging/first_load.css */
[data-testid="stElementContainer"]:has(.or-ready) {display: none;}
/* 재방문 코드는 가운데서 끊기지 않게 (사이드바에서 «…0GG4-» / «00YT»로 쪼개졌음, 2026-11-11) */
.or-code {white-space: nowrap; font-family: Consolas, monospace; font-size: 0.85rem;}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


READY = '<span class="or-ready"></span>'


def ready() -> None:
    """«다 그렸음» 표시. app/main.py가 CSS 바로 다음(화면 맨 위)에 그림. 패키지에서는 이게 그려지기 전까지
    index.html에 넣은 packaging/first_load.css가 «불러오는 중»으로 화면을 가림 (첫 실행, 2026-11-10).
    맨 끝에 두었더니 분석·AI 계획·보고서처럼 화면 가운데서 오래 도는 동안 표시가 없어 진행 상자를 가렸음."""
    st.markdown(READY, unsafe_allow_html=True)


@st.dialog(msg.INTRO_TITLE, width="large")
def help_dialog() -> None:
    """«오름 사용법» 팝업 (화면 설계 7장). 예전엔 첫 화면에 늘 떠 있어 질문 칸이 밀렸음 (2026-11-10)."""
    for col, (step, text) in zip(st.columns(len(msg.INTRO_STEPS)), msg.INTRO_STEPS, strict=True):
        col.markdown(f"**{step}**  \n{text}")
    st.caption(msg.INTRO_NOTE)
    if st.button(msg.INTRO_OK, key="intro_ok", type="primary"):
        st.rerun()


def header(caption: str) -> None:
    """로고 칸 + 이름 + 부제 한 줄 (오른쪽 위에 «오름 사용법»), 그 아래 데이터·AI 상태."""
    logo = (
        '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#E1F5EE" stroke-width="2" '
        'stroke-linejoin="round"><path d="M2 19 L9 8 L13 14 L16 10 L22 19 Z"/></svg>'
    )
    with st.container(horizontal=True, vertical_alignment="top"):
        st.markdown(
            f'<div class="or-head"><div class="or-logo">{logo}</div><div>'
            f'<p class="or-title">{escape(msg.APP_TITLE)}</p><p class="or-sub">{escape(msg.APP_SUBTITLE)}</p>'
            "</div></div>",
            unsafe_allow_html=True,
        )
        if st.button(msg.HELP_BUTTON, key="help", icon=":material/help:", type="tertiary", width="content"):
            help_dialog()
    st.caption(caption)


def steps(now: int) -> None:
    """① 묻기 → ② 받기 → ③ 받아 가기를 3칸 진행 막대로."""
    cells = "".join(
        f'<div class="or-step {"now" if i == now else "done" if i < now else ""}"><i></i>'
        f"<span>{escape(s)}</span></div>"
        for i, s in enumerate(msg.STEPS)
    )
    st.markdown(f'<div class="or-steps">{cells}</div>', unsafe_allow_html=True)


@contextmanager
def card(title: str | None = None, *, hero: bool = False, quiet: bool = False):
    """테두리 카드. 제목은 질문형으로 («얼마나 늘었나?»).

    hero: 화면의 결론 (판정 카드). 테두리 대신 옅은 강조색 바탕으로 한 단계 위에 둠.
    quiet: 보조 정보 (재방문 코드 등). 테두리 없이 가볍게.
    모든 카드가 같은 무게로 보이던 것을 나눔 (2026-11-06 디자인 점검).
    """
    key = "or_hero" if hero else "or_quiet" if quiet else None
    with st.container(border=not (hero or quiet), key=key):
        if title:
            st.markdown(f'<p class="or-card-title">{escape(title)}</p>', unsafe_allow_html=True)
        yield


def verdict(verdict_key: str, headline: str | None = None) -> None:
    """판정 배지 + 결론 한 줄. headline이 있으면 배지와 같은 말 대신 결론 문장(«…% 많았습니다»)을 씀."""
    fg, bg = VERDICT_COLOR[verdict_key]
    st.markdown(
        f'<div class="or-verdict"><span class="or-badge" style="color:{fg};background:{bg}">'
        f"{escape(msg.VERDICT_SHORT[verdict_key])}</span>"
        f"<b>{escape(headline or msg.VERDICT_BADGE[verdict_key][1])}</b></div>",
        unsafe_allow_html=True,
    )


def effect_strip(effect, tips: list[str] | None = None, real_tip: str | None = None) -> None:
    """가짜 사건(회색 점)들 사이에서 실제 사건(판정 색 점)이 어디쯤인지 한 줄로.

    오름은 신뢰 구간 대신 가짜 사건과 견주어 판정하므로, 그 견주기를 그대로 그립니다.
    값은 화면 안에서만 씁니다 (placebo_z는 기록·LLM으로 나가지 않음).
    tips·real_tip은 점에 마우스를 올렸을 때 보일 글 (어느 지역인지, 얼마나 벌어졌는지).
    tips는 회색 점 순서대로.
    점을 키우고 세로로 더 흩어, 붙어 있는 점도 하나씩 가리킬 수 있게 했습니다 (2026-11-13 사용자 제보).
    """
    zs, z = effect.placebo_z, effect.z
    if effect.verdict == "undecidable" or not zs or z is None:
        return
    lo, hi = min(*zs, z, 0.0), max(*zs, z, 0.0)
    pad = (hi - lo) * 0.06 or 1.0
    lo, hi = lo - pad, hi + pad
    w, h, mid = 640, 104, 52
    rows = (-30, -18, -6, 6, 18, 30)  # 회색 점을 흩는 세로 자리 (뜻 없음). 가운데 줄은 실제 사건 자리로 비움

    def tip(text: str | None) -> str:
        return f"<title>{escape(text)}</title>" if text else ""

    def x(v: float) -> float:
        return 12 + (v - lo) / (hi - lo) * (w - 24)

    named = tips if tips and len(tips) == len(zs) else [None] * len(zs)
    dots = "".join(
        f'<circle class="or-dot" cx="{x(v):.1f}" cy="{mid + rows[i * 5 % len(rows)]}" r="5" fill="#B4B2A9" '
        f'opacity="0.75" stroke="#FFFFFF" stroke-width="1">{tip(named[i])}</circle>'
        for i, v in enumerate(zs)
    )
    zero = x(0.0)
    rx = x(z)
    anchor = "end" if rx > w - 60 else "start" if rx < 60 else "middle"
    real = (
        f'<circle class="or-dot" cx="{rx:.1f}" cy="{mid}" r="10" fill="{DOT[effect.verdict]}" '
        f'stroke="#FFFFFF" stroke-width="2">{tip(real_tip)}</circle>'
        f'<text x="{rx:.1f}" y="{mid - 16}" font-size="11" fill="#3A3D39" text-anchor="{anchor}">'
        f"{escape(msg.STRIP_REAL)}</text>"
    )
    # 가로선 양 끝에 방향을 적음 («차이 없음» 글자와 겹치는 쪽은 뺌)
    ends = ""
    if zero > 190:
        ends += f'<text x="12" y="{h - 4}" font-size="11" fill="#6B6F6A">{escape(msg.STRIP_LEFT)}</text>'
    if zero < w - 190:
        ends += (
            f'<text x="{w - 12}" y="{h - 4}" font-size="11" fill="#6B6F6A" text-anchor="end">'
            f"{escape(msg.STRIP_RIGHT)}</text>"
        )
    svg = (
        f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" role="img" '
        f'aria-label="{escape(msg.STRIP_ARIA)}">'
        f'<line x1="12" x2="{w - 12}" y1="{mid}" y2="{mid}" stroke="#E3E5E1"/>'
        f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="12" y2="{h - 18}" stroke="#6B6F6A" '
        'stroke-dasharray="3 3"/>'
        f'<text x="{zero:.1f}" y="{h - 4}" font-size="11" fill="#6B6F6A" text-anchor="middle">'
        f"{escape(msg.STRIP_ZERO)}</text>{ends}{dots}{real}</svg>"
    )
    n = effect.n_placebo or len(zs)
    note = msg.STRIP_NOTE[effect.route].format(n=n) + msg.STRIP_NOTE_READ + msg.STRIP_NOTE_AXIS
    if tips:
        note += msg.STRIP_NOTE_HOVER
    if effect.p is not None:  # p = (실제만큼 큰 가짜 사건 수 + 1) / (N + 1)
        m = max(1, round(effect.p * (n + 1))) - 1
        note += msg.STRIP_NOTE_SOME.format(m=m) if m else msg.STRIP_NOTE_NONE
    st.markdown(svg, unsafe_allow_html=True)
    st.caption(note)


CHECK_ICON = {"ok": ("✓", "#0F6E56"), "warn": ("⚠", "#B26A00"), "info": ("•", "#6B6F6A")}


def check_list(items: list[tuple[str, str, str]]) -> None:
    """«믿어도 되나?» 목록. 줄마다 (종류, 항목 이름, 문장): 아이콘 칸 + 굵은 항목 이름 + 문장.

    문장이 길어 줄이 바뀌어도 아이콘 아래로 들어가지 않고 글 칸 안에서 이어집니다.
    검사한 것(✓ 통과, ⚠ 주의)과 검사가 아닌 참고(•)를 두 묶음으로 나누고 묶음마다 아이콘의 뜻을 적습니다.
    한 목록에 섞여 있어 «•»가 통과하지 못한 검사처럼 읽혔음 (2026-11-13 사용자 제보).
    """

    def group(head: str, rows: list[tuple[str, str, str]]) -> str:
        if not rows:
            return ""
        body = "".join(
            '<div style="display:flex;gap:0.6rem;align-items:baseline;padding:0.3rem 0">'
            f'<span style="flex:0 0 1.2rem;text-align:center;font-weight:700;color:{CHECK_ICON[kind][1]}">'
            f"{CHECK_ICON[kind][0]}</span>"
            f"<span><b>{escape(title)}</b><br>{escape(text)}</span></div>"
            for kind, title, text in rows
        )
        style = "font-size:0.82rem;color:#6B6F6A;margin:0.6rem 0 0.1rem"  # CSS 파일은 건드리지 않음
        return f'<p style="{style}">{escape(head)}</p>{body}'

    tests = [i for i in items if i[0] != "info"]
    notes = [i for i in items if i[0] == "info"]
    html = group(msg.CHECK_GROUP_TESTS, tests) + group(msg.CHECK_GROUP_NOTES, notes)
    st.markdown(html, unsafe_allow_html=True)


def progress(done: int, total: int) -> None:
    pct = 0 if total == 0 else round(100 * done / total)
    st.markdown(f'<div class="or-progress"><i style="width:{pct}%"></i></div>', unsafe_allow_html=True)
