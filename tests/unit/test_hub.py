"""허브 보충 (fetch_hub) — API는 가짜로 바꿔 끼우고 네트워크 없이 시험합니다."""

from datetime import date

import pytest

from oreum.data import hub, refs

GENDERS = ["남", "여"]
AGES = ["10세미만", "10대", "20대", "30대", "40대", "50대", "60대", "70대이상"]


def day_rows(d: str) -> list[dict]:
    """허브 원본 모양 하루치 688행 (가상 값)."""
    return [
        {"baseDate": d, "city": e.city, "emd": e.emd_nm, "gender": g, "ageGroup": a,
         "resdPop": "2", "workPop": "1", "visitPop": "3"}
        for e in refs.emd().itertuples()
        for g in GENDERS
        for a in AGES
    ]  # fmt: skip


class FakeApi:
    def __init__(self):
        self.calls = 0

    def __call__(self, api, key, params):
        self.calls += 1
        rows = day_rows(params["startDate"])
        n = params["number"]
        page = rows[(n - 1) * hub.PAGE : n * hub.PAGE]
        return {"totCnt": len(rows), "hasMore": n * hub.PAGE < len(rows), "data": page}


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(hub, "call", fake)
    monkeypatch.setattr(hub.bundle, "coverage", lambda: (date(2024, 8, 19), date(2024, 12, 31)))
    return fake


def test_내장_데이터_밖_날짜를_받아_캐시에_쌓는다(api, tmp_path):
    cov = hub.fetch_hub(date(2024, 12, 30), date(2025, 1, 2), allow_network=True, key="k-test",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert cov.days_missing == [] and cov.source == "mixed"
    assert cov.calls_used == 2 * 7 and api.calls == 14  # 2일 × 688행 = 7페이지
    assert (tmp_path / "pop" / "20250101.csv").exists()
    assert hub.calls_used_today("pop", date(2026, 11, 4), tmp_path) == 14
    agg = hub.cached_pop(date(2025, 1, 1), date(2025, 1, 2), tmp_path)
    assert len(agg) == 2 * 43 and (agg["visit"] == 3 * 16).all()


def test_이미_받은_날은_다시_부르지_않는다(api, tmp_path):
    kw = {"allow_network": True, "key": "k-test", "today": date(2026, 11, 4), "cache": tmp_path}
    hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 1), **kw)
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 1), **kw)
    assert cov.calls_used == 0 and api.calls == 7 and cov.source == "api"


def test_한도를_넘게_필요하면_받지_않는다(api, tmp_path):
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 12, 31), allow_network=True, key="k-test",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert api.calls == 0 and len(cov.days_missing) == 365 and "한도" in cov.note


def test_인터넷을_끄면_부르지_않는다(api, tmp_path):
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 3), allow_network=False, cache=tmp_path)
    assert api.calls == 0 and len(cov.days_missing) == 3 and "내장 데이터로만" in cov.note


def test_403이면_바로_멈추고_키를_남기지_않는다(monkeypatch, tmp_path):
    def deny(api, key, params):
        raise hub.QuotaExceeded("HTTP 429")

    monkeypatch.setattr(hub, "call", deny)
    monkeypatch.setattr(hub.bundle, "coverage", lambda: None)
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 1), allow_network=True, key="secret-key-value",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert cov.days_missing == [date(2025, 1, 1)] and "429" in cov.note and "secret-key-value" not in cov.note


def test_totCnt가_다르면_그날은_저장하지_않는다(monkeypatch, tmp_path):
    def short(api, key, params):
        return {"totCnt": 688, "hasMore": False, "data": day_rows(params["startDate"])[:100]}

    monkeypatch.setattr(hub, "call", short)
    with pytest.raises(hub.HubError, match="totCnt"):
        hub.fetch_day("pop", date(2025, 1, 1), "k", [10], tmp_path)
    assert not (tmp_path / "pop" / "20250101.csv").exists()


def test_보충한_날을_내장_데이터와_합쳐_패널로(api, tmp_path, monkeypatch):
    from oreum.data import bundle

    hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 2), allow_network=True, key="k-test",
                  today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    panel = bundle.load_pop("pop_visit", date(2024, 12, 31), date(2025, 1, 2),
                            extra=hub.cached_pop(date(2025, 1, 1), date(2025, 1, 2), tmp_path))  # fmt: skip
    assert sorted({d.isoformat() for d in panel["date"]}) == ["2024-12-31", "2025-01-01", "2025-01-02"]
    assert len(panel) == 3 * 43


def test_허브_서버_오류_502는_기다렸다_다시_시도한다(monkeypatch):
    """2026-11-05: 같은 요청이 502와 200을 오갔음. 몇 번 실패해도 결국 받아야 함."""
    import io
    import urllib.error

    tries = []

    def fake_urlopen(url, timeout):
        tries.append(url)
        if len(tries) < 4:
            raise urllib.error.HTTPError(url, 502, "Bad Gateway", None, None)
        return io.BytesIO(b'{"totCnt": 0, "data": []}')

    monkeypatch.setattr(hub.urllib.request, "urlopen", fake_urlopen)
    assert hub.call("api", "key", {}, waits=(0, 0, 0, 0, 0)) == {"totCnt": 0, "data": []}
    assert len(tries) == 4
    tries.clear()
    monkeypatch.setattr(
        hub.urllib.request,
        "urlopen",
        lambda url, timeout: (_ for _ in ()).throw(urllib.error.HTTPError(url, 502, "x", None, None)),
    )
    with pytest.raises(hub.HubError, match="502"):
        hub.call("api", "key", {}, waits=(0, 0))
