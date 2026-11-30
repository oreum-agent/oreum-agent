"""소개(랜딩) 화면: 화면을 열 때마다 묻기 앞에 한 번 보여 줍니다 (2026-11-15 사용자 요청).

무엇을 하는 서비스인지 한 줄 → 예시 결과 → 세 단계 → 받아 가는 것 → 믿을 수 있는 까닭 → 바닥글 순서.
센터 PC는 여러 사람이 같이 써서, 기억해 두지 않고 새 화면마다 보여 줍니다. 사이드바는 그리지 않습니다.
"""

from __future__ import annotations

from html import escape

import streamlit as st
from views import ui

from oreum.report import messages as msg

ss = st.session_state

# 칸마다 붙는 작은 그림 (선 그림 하나씩, 24px)
_ICON = {
    "ask": '<path d="M4 20h4L19 9l-4-4L4 16v4Z"/><path d="M13 7l4 4"/>',
    "get": '<path d="M12 4v11"/><path d="M7 10l5 5 5-5"/><path d="M4 19h16"/>',
    "take": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/><path d="M10 14l2 2 4-4"/>',
    "verdict": '<circle cx="12" cy="12" r="8"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
    "figures": '<path d="M4 19h16"/><path d="M5 15l4-5 4 3 6-7"/>',
    "report": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/><path d="M10 13h6M10 17h6"/>',
    "check": '<path d="M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "rule": '<path d="M4 7h16M4 12h16M4 17h10"/>',
    "dice": '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r="1"/>'
    '<circle cx="15" cy="15" r="1"/><circle cx="15" cy="9" r="1"/><circle cx="9" cy="15" r="1"/>',
}


def _icon(name: str) -> str:
    return (
        '<span class="or-land-ic"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" '
        'stroke="#0F6E56" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{_ICON[name]}</svg></span>"
    )


def _items(rows: list[tuple[str, str, str]]) -> str:
    """칸 여럿을 한 줄에 (좁은 화면에서는 아래로 쌓임). rows는 (그림 이름, 제목, 설명)."""
    cells = "".join(
        f'<div class="or-land-item">{_icon(icon)}<b>{escape(title)}</b><p>{escape(text)}</p></div>'
        for icon, title, text in rows
    )
    # 넷이면 4열 또는 2×2로만: 폭에 맞춰 저절로 나누면 3장 + 1장이 됐음 (2026-11-16)
    four = " or-land-four" if len(rows) == 4 else ""
    return f'<div class="or-land-grid{four}">{cells}</div>'


def _example() -> str:
    """예시 결과 카드: 결과 화면의 «한눈에 보기»를 본뜬 것. 줄은 실제로 돌린 결과 그대로 (시험이 맞춰 봄)."""
    color, bg = ui.VERDICT_COLOR["strong"]
    rows = "".join(
        f'<div class="or-land-row"><span>{escape(label)}</span><span>{escape(text)}</span></div>'
        for label, text in msg.LANDING_EXAMPLE_ROWS
    )
    chip = ui.chip(msg.CHIP_PLACEBO.format(n=msg.LANDING_EXAMPLE_PLACEBO))
    return (
        f'<div class="or-land-card"><p class="or-land-tag">{escape(msg.LANDING_EXAMPLE_TAG)}</p>'
        f'<p class="or-land-q">«{escape(msg.ASK_EXAMPLES[msg.LANDING_EXAMPLE])}»</p>'
        f'<p class="or-land-verdict"><span style="color:{color};background:{bg}">'
        f"{escape(msg.VERDICT_SHORT['strong'])}</span>{chip}</p>"
        f'<p class="or-land-glance">{escape(msg.GLANCE_TITLE)}</p>{rows}</div>'
    )


def _start(key: str) -> None:
    if st.button(
        msg.LANDING_START, key=key, type="primary", icon=":material/arrow_forward:", width="content"
    ):
        ss.step = ss.pop("landing_from", "ask")  # 머리글 «오름 소개»로 왔으면 있던 단계로 돌아감
        st.rerun()


def landing_view() -> None:
    st.markdown(f'<div class="or-head">{ui.brand()}</div>', unsafe_allow_html=True)
    with st.container(key="or_land_hero"):
        left, right = st.columns([1.15, 1], gap="large", vertical_alignment="center")
        with left:
            st.markdown(
                f'<p class="or-land-title">{escape(msg.LANDING_TITLE).replace(", ", ",<br>", 1)}</p>'
                f'<p class="or-land-lead">{escape(msg.LANDING_LEAD)}</p>',
                unsafe_allow_html=True,
            )
            _start("landing_start")
            st.caption(msg.LANDING_START_NOTE)
        with right:
            st.markdown(_example(), unsafe_allow_html=True)

    icons = ("ask", "get", "take")
    st.markdown(
        f'<p class="or-land-h">{escape(msg.LANDING_STEPS_TITLE)}</p>'
        + _items([(i, s, t) for i, (s, t) in zip(icons, msg.INTRO_STEPS, strict=True)])
        + f'<p class="or-land-h">{escape(msg.LANDING_TAKE_TITLE)}</p>'
        + _items(
            [
                ("verdict", *msg.LANDING_TAKE_VERDICT),
                ("figures", *msg.TAKE_FIGURES),
                ("report", *msg.TAKE_REPORT),
                ("check", *msg.LANDING_TAKE_CHECK),
            ]
        )
        + f'<p class="or-land-h">{escape(msg.LANDING_TRUST_TITLE)}</p>'
        + _items([(i, t, x) for i, (t, x) in zip(("lock", "rule", "dice"), msg.LANDING_TRUST, strict=True)])
        + f'<p class="or-land-end">{escape(msg.LANDING_END)}</p>',
        unsafe_allow_html=True,
    )
    with st.container(key="or_land_end", horizontal=True, horizontal_alignment="center"):
        _start("landing_start_end")
    lines = "".join(f"<p>{escape(line)}</p>" for line in msg.LANDING_FOOTER)
    st.markdown(
        f'<div class="or-land-foot"><div class="or-head">{ui.brand()}</div>{lines}</div>',
        unsafe_allow_html=True,
    )
