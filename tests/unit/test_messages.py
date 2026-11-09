"""화면 문구 (oreum/report/messages.py)."""

from __future__ import annotations


def test_계획_점검_코드는_모두_한국어_이름이_있다():
    """«Agent 기록»에 COMMERCIAL_R 같은 코드가 그대로 보였음 (2026-11-09)."""
    from typing import get_args

    from oreum.report import messages as msg
    from oreum.schema.plan import Problem, ProblemCode

    assert set(get_args(ProblemCode)) == set(msg.PROBLEM_LABEL)
    ps = [Problem(code="SAID_DAYS", severity="error", field="targets", detail="x"),
          Problem(code="COMMERCIAL_R", severity="warn", field="commercial", detail="x")]  # fmt: skip
    line = msg.check_log(ps)
    assert line == "고칠 것 있음 (행사 날짜 확인 필요), 주의 (영리 목적 반출 제한)"
    assert msg.check_log(ps[1:]) == "통과, 주의 (영리 목적 반출 제한)" and msg.check_log([]) == "통과"
