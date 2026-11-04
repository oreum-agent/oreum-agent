"""오래 걸리는 작업(계획·분석·보고서)을 «한 번만» 돌리기.

Streamlit은 실행 중에 버튼을 다시 누르면 하던 일을 끊고 처음부터 다시 돌립니다. 그래서 버튼을 누르면
할 일만 적어 두고(start) 곧바로 다시 그립니다. 다시 그릴 때 버튼은 잠기고, 진행 상황 상자 안에서 일을
합니다(run). 다른 버튼 때문에 끊겨도 적어 둔 일이 남아 있어 이어서 다시 돌고, 끝나거나 오류가 나면 지웁니다.
"""

from __future__ import annotations

from collections.abc import Callable

import streamlit as st

ss = st.session_state


def busy() -> bool:
    """할 일이 남아 있으면 True (그동안 실행 버튼은 잠급니다)."""
    return ss.get("job") is not None


def start(name: str, **params) -> None:
    """할 일을 적고 다시 그립니다. 이미 할 일이 있으면 무시합니다 (여러 번 눌러도 한 번)."""
    if not busy():
        ss.job = {"name": name, **params}
    st.rerun()


def run(name: str, label: str, done: str, work: Callable[[dict, object], None]) -> None:
    """적어 둔 일이 name이면 진행 상황 상자 안에서 work(params, 상자)를 돌리고 다시 그립니다."""
    job = ss.get("job")
    if job is None or job["name"] != name:
        return
    with st.status(label, expanded=True) as box:
        try:
            work(job, box)
        except Exception:  # 끊김(다시 그리기)은 Exception이 아니라서 여기 오지 않고 일이 남음
            ss.job = None
            box.update(state="error")
            raise
        box.update(label=done, state="complete", expanded=False)
    ss.job = None
    st.rerun()
