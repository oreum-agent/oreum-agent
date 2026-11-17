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
AI_TRACE = ("plan_seconds", "loop", "session", "said", "asked", "ai_plan", "keep_filters", "question_raw")


# 소개 화면에 다녀와도 남길 칸 (위젯 key). 소개 화면에서는 사이드바와 본문 칸이 그려지지 않아 브라우저가
# 그 칸의 값을 잊음. 서버가 다시 내려보내지 않으면 돌아왔을 때 스위치가 꺼져 있고 칸이 비어 있음
# (2026-11-16 «가상 데이터로 미리 보기»가 조용히 꺼져 센터 CSV를 요구했음).
# 새 칸을 만들면 여기 넣을지 정함 (tests/unit/test_app.py가 key마다 정했는지 봄).
KEEP_KEYS = (
    "synthetic", "allow_network", "model", "revisit_code",  # 사이드바
    "question", "commercial", "ask_other",  # 묻기
    "f_metric", "f_kind", "f_one", "f_regions", "f_start", "f_end", "f_rain",  # 입력 폼
    "filter_col", "filter_word", "focus_pick",  # 계획 확인의 좁히기·보고서 초점
    "center_dir",  # 받기의 폴더 칸
    "add_level",  # 결과의 수준 그림 더하기
)  # fmt: skip
KEEP_PREFIXES = ("st_", "map_ds_", "map_")  # 지역별 시작일, 모르는 파일의 데이터·칼럼 연결
_BUTTON_PREFIXES = ("map_go_",)  # 위와 앞 글자가 같은 단추 (단추의 값은 적어 넣을 수 없음)


def keep_widgets() -> None:
    """소개 화면으로 가기 전에 칸의 값을 칸이 아닌 자리(ss.kept)에 담아 둡니다."""
    ss.kept = {
        k: ss[k]
        for k in list(ss.keys())
        if k in KEEP_KEYS or (str(k).startswith(KEEP_PREFIXES) and not str(k).startswith(_BUTTON_PREFIXES))
    }


def restore_widgets() -> None:
    """소개 화면에서 돌아온 첫 실행에서, 칸을 그리기 전에 담아 둔 값을 다시 넣습니다.
    값을 직접 적어 넣어야 Streamlit이 브라우저에 내려보냅니다 (app/main.py의 _refresh_model과 같은 꼴)."""
    for k, v in ss.pop("kept", {}).items():
        ss[k] = v


# «새 질문»·«이번 결과 지우기» 뒤에도 남기는 것: 같은 사람이 이어서 쓰므로 내가 만든 보고서 목록과
# «전에 만든 보고서»의 «그대로 두기» 답
STAY_ON_NEW = ("my_runs", "old_runs_kept")


def new_question() -> None:
    """«새 질문»·«이번 결과 지우기»: 화면 상태를 비우고 묻기로 갑니다.

    «가상 데이터로 미리 보기»는 끕니다: 켜진 채 다음 질문을 하면 가상 결과를 진짜로 오해할 수 있음
    (2026-11-16). 껐다는 것은 묻기 화면이 한 번 알립니다 (ss.synthetic_off).
    상태만 지우면 브라우저가 칸에 들고 있던 값(스위치, 재방문 코드)이 그대로 보이므로, 비울 칸은 값을 적어
    넣어 브라우저에 내려보냅니다.
    """
    was_synthetic = bool(ss.get("synthetic"))
    for k in list(ss.keys()):
        if k not in STAY_ON_NEW:
            del ss[k]
    ss.step = "ask"  # 지우면 소개부터 다시 나와서, 이어 묻는 사람은 묻기로 바로 (2026-11-15)
    ss.synthetic = False
    ss.revisit_code = ""
    if was_synthetic:
        ss.synthetic_off = True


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
