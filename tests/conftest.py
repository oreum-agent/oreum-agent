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


@pytest.fixture(autouse=True)
def _hub_cache_empty(monkeypatch, tmp_path_factory):
    """시험은 이 PC의 실제 허브 캐시(data/cache/hub)를 읽지 않고 빈 폴더를 봅니다.

    허브에서 2025년치를 받아 캐시가 차자, «2025년 11월은 내장 데이터에도 캐시에도 없다»를 전제한 시험이
    실패했음 (2026-11-10, 받기와 시험을 같이 돌리다 드러남). 캐시를 쓰는 시험은 cache=tmp_path를 직접 넘김.
    """
    from oreum.data import hub

    monkeypatch.setattr(hub, "HUB_CACHE", tmp_path_factory.mktemp("hub_cache"))


@pytest.fixture(autouse=True)
def _runs_empty(monkeypatch, tmp_path_factory):
    """시험은 이 PC의 실제 결과 폴더(runs)를 읽거나 쓰지 않고 빈 폴더를 봅니다 (2026-11-10).

    첫 화면이 «전에 만든 보고서» 안내를 내면서, 실제 runs에 남은 점검 기록 때문에 화면 시험이 PC마다 달라질 수
    있게 됨. runs를 쓰는 시험은 runs_dir=tmp_path를 직접 넘기거나 RUNS_DIR을 다시 바꿈.
    """
    from oreum import pipeline

    monkeypatch.setattr(pipeline, "RUNS_DIR", tmp_path_factory.mktemp("runs"))


@pytest.fixture(autouse=True)
def _no_real_env(monkeypatch, tmp_path_factory):
    """시험은 이 PC의 실제 .env와 환경 변수의 키를 읽지 않습니다 (2026-11-11 설계 점검).

    전에는 화면 시험 16개가 «AI 키가 있으면 건너뜀»이라, 키가 있는 개발 PC에서는 키 없는 이용자의 주 경로
    (폼 → 계획 확인 → 분석 → 보고서)가 한 번도 돌지 않고 CI에서만 돌았음. 이제 모든 시험이 빈 .env를 봄.
    AI가 필요한 시험은 oreum.llm.make_client를 가짜로 바꿔 쓰고, 키 저장 시험은 env_path를 직접 넘김.
    """
    from oreum import config

    monkeypatch.setattr(config, "ENV_PATH", tmp_path_factory.mktemp("env") / ".env")
    for name in config.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def bundle_from_2023_11(monkeypatch):
    """내장 유동인구가 2023-11-01부터인 것처럼 봅니다 (2026-11-13까지의 내장 기간).

    «내장 데이터에 없는 날»을 전제한 시험이 실제 내장 기간에 기대고 있어, 내장을 2023-07-01부터로 늘리자
    세 개가 떨어졌음 (2026-11-13). 내장이 더 늘어도 흔들리지 않게, 그런 시험은 이 고정 기간을 씁니다.
    """
    from datetime import date

    from oreum.data import bundle

    start = date(2023, 11, 1)
    raw, cov = bundle._pop_raw, bundle.coverage
    monkeypatch.setattr(bundle, "_pop_raw", lambda d: raw(d)[lambda df: df["date"] >= start.isoformat()])
    monkeypatch.setattr(bundle, "coverage", lambda *a, **k: (start, cov(*a, **k)[1]))
