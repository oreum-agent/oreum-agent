"""시험 공통 설정."""

import pytest


@pytest.fixture(autouse=True)
def _hub_quota_default(monkeypatch):
    """시험은 허브 하루 한도를 기본값(1,000회)으로 봅니다.

    한도는 이 PC의 .env(설정 «허브 하루 호출 한도»)에서 읽는데, 증량된 값을 적어 두면 «한도를 넘으면 알린다»
    같은 시험이 PC마다 달라짐 (2026-11-10). 한도를 바꾸는 시험은 hub.QUOTA_ENV를 다시 바꿔 씁니다.
    """
    from oreum.data import hub

    monkeypatch.setattr(hub, "QUOTA_ENV", {n: f"OREUM_TEST_UNSET_QUOTA_{n.upper()}" for n in hub.QUOTA_ENV})
