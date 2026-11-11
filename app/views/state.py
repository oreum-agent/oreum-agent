"""계획이 바뀔 때 화면 상태를 정리하는 한 곳.

계획(ss.draft·ss.check)을 바꾸는 자리가 네 곳(폼·AI 제출, 조건 상자, 재방문 코드, «계획 다시 보기»)이고
자리마다 지우는 목록을 따로 들고 있어서, 한 곳에만 빠진 것이 버그가 됐습니다
(2026-11-11 설계 점검 A3·A4: 재방문 코드로 계획을 바꿔도 앞 계획 기준의 센터 파일 확인이 남아,
새 계획에 필요한 달이 폴더에 없어도 «확인»으로 보이고 분석 단추가 열렸음).

그래서 ss.draft·ss.check는 이 파일에서만 바꿉니다 (tests/unit/test_conventions.py가 지킴).
"""

from __future__ import annotations

import streamlit as st

from oreum.data.ingest import clear_uploads

ss = st.session_state

# 앞 계획으로 만든 것. 계획이 바뀌면 맞지 않으므로 늘 지웁니다
PLAN_RESULTS = (
    "manifest",  # 센터 파일 확인 결과 (계획의 데이터·기간 기준)
    "upload_sig",
    "center_checked",
    "analysis",
    "render",
    "render_key",
    "code",
    "analyze_error",
    "report_error",
    "auto_run",
)
# AI가 계획을 세운 과정. 불러온 계획(재방문 코드, 만든 보고서)에는 없는 것이라 그때만 지웁니다
AI_TRACE = ("plan_seconds", "loop", "session", "said", "asked", "ai_plan", "keep_filters")


def _drop_results() -> None:
    for k in PLAN_RESULTS:
        ss.pop(k, None)
    clear_uploads()  # 끌어다 놓은 파일도 앞 계획 기준으로 읽은 것


def set_plan(draft, check, *, step: str | None = "review", loaded: bool = False) -> None:
    """계획을 바꾸고, 앞 계획으로 만든 것(파일 확인·분석·보고서)을 지웁니다.

    step=None이면 단계는 그대로 둡니다 (계획 확인 화면의 조건 상자).
    loaded=True는 AI·폼이 아니라 불러온 계획: AI가 계획을 세운 기록도 지웁니다.
    """
    _drop_results()
    ss.pop("plan_fail", None)  # «AI가 계획을 마치지 못했습니다» 안내는 계획이 정해지면 끝
    if loaded:
        for k in AI_TRACE:
            ss.pop(k, None)
    ss.draft, ss.check = draft, check
    if step is not None:
        ss.step = step


def drop_plan() -> None:
    """«계획 고치기»: 계획을 내려놓고 폼으로 돌아갑니다. ai_plan·keep_filters는 폼이 이어서 씁니다."""
    _drop_results()
    for k in ("draft", "check", "loop", "session", "plan_seconds", "plan_fail"):
        ss.pop(k, None)
