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


def test_필요한_날만_받고_나머지는_모자란_날로_세지_않는다(api, tmp_path):
    """제주 전체 이례성은 보는 기간과 예년 같은 기간만 씀: 그 사이 날은 받지 않음 (2026-11-13)."""
    need = {date(2025, 1, 2), date(2025, 1, 5)}
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 7), allow_network=True, key="k-test",
                        today=date(2026, 11, 4), cache=tmp_path, wanted=need.__contains__)  # fmt: skip
    assert cov.calls_used == 2 * 7 and api.calls == 14 and cov.days_missing == []
    assert sorted(p.stem for p in (tmp_path / "pop").glob("*.csv")) == ["20250102", "20250105"]
    off = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 7), allow_network=False, cache=tmp_path,
                        wanted=lambda d: d.day <= 3)  # fmt: skip
    assert off.days_missing == [date(2025, 1, 1), date(2025, 1, 3)]  # 4~7일은 묻지 않았으니 세지 않음


def test_이미_받은_날은_다시_부르지_않는다(api, tmp_path):
    kw = {"allow_network": True, "key": "k-test", "today": date(2026, 11, 4), "cache": tmp_path}
    hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 1), **kw)
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 1), **kw)
    assert cov.calls_used == 0 and api.calls == 7 and cov.source == "api"


def test_한도를_넘게_필요하면_받지_않는다(api, tmp_path):
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 12, 31), allow_network=True, key="k-test",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert api.calls == 0 and len(cov.days_missing) == 365 and "한도" in cov.note
    # 하루 한도보다 많으면 «내일 다시» 해도 안 됨 (2026-11-10 패키지 점검 ⑥)
    assert "하루에 다 받을 수 없습니다" in cov.note and "내일" not in cov.note


def test_오늘_남은_한도만_모자라면_내일_다시_하라고_한다(api, tmp_path):
    hub._add_calls("pop", 900, date(2026, 11, 4), tmp_path)  # 오늘 이미 900회 씀 → 50회 남음
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 10), allow_network=True, key="k-test",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert api.calls == 0 and "내일 다시" in cov.note


def test_인터넷을_끄면_부르지_않는다(api, tmp_path):
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 3), allow_network=False, cache=tmp_path)
    assert api.calls == 0 and len(cov.days_missing) == 3 and "내장 데이터로만" in cov.note


def test_403이면_바로_멈추고_쉬운_말로_알리고_키를_남기지_않는다(monkeypatch, tmp_path):
    def deny(api, key, params):
        raise hub.QuotaExceeded("HTTP 429")

    monkeypatch.setattr(hub, "call", deny)
    monkeypatch.setattr(hub.bundle, "coverage", lambda: None)
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 1, 1), allow_network=True, key="secret-key-value",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert cov.days_missing == [date(2025, 1, 1)] and "secret-key-value" not in cov.note
    # «HTTP 429» 숫자 대신 쉬운 말과 할 수 있는 일, 그리고 오늘은 다시 부르지 않게 한도를 다 쓴 것으로 적음
    assert "HTTP" not in cov.note and "오늘 호출 한도" in cov.note and "내일" in cov.note
    assert hub.calls_left_today("pop", date(2026, 11, 4), tmp_path) == 0


def test_하루_한도는_설정에서_바꾸고_경고와_멈춤이_따라간다(api, tmp_path, monkeypatch):
    """증량(예: 20,000회)이 승인돼도 1,000회가 박혀 있어 950회에서 멈췄음 (2026-11-10)."""
    monkeypatch.setattr(hub, "QUOTA_ENV", {"pop": "Q_POP", "bus": "Q_BUS"})
    values = {"Q_POP": "20,000"}
    monkeypatch.setattr(hub, "read_env", lambda name: values.get(name))
    assert hub.daily_quota("pop") == 20000 and hub.quota_stop("pop") == 19000
    assert hub.daily_quota("bus") == hub.DAILY_QUOTA  # 안 적은 데이터는 기본값
    cov = hub.fetch_hub(date(2025, 1, 1), date(2025, 12, 31), allow_network=True, key="k-test",
                        today=date(2026, 11, 4), cache=tmp_path)  # fmt: skip
    assert cov.days_missing == [] and api.calls == 365 * 7  # 예전 한도(950회)였으면 받지 않았을 양
    for bad in ("", "0", "-5", "많이"):  # 이상한 값은 기본값
        values["Q_POP"] = bad
        assert hub.daily_quota("pop") == hub.DAILY_QUOTA


def test_totCnt가_다르면_그날은_저장하지_않는다(monkeypatch, tmp_path):
    def short(api, key, params):
        return {"totCnt": 688, "hasMore": False, "data": day_rows(params["startDate"])[:100]}

    monkeypatch.setattr(hub, "call", short)
    with pytest.raises(hub.HubError, match="행 수"):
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
