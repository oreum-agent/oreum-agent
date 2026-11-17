"""중국인 방문인구(허브 589) 묶음: 하루치 검사, 내장 파일 읽기, 빈 구간, 받기."""

from datetime import date

import pandas as pd
import pytest

from oreum.data import bundle, hub, refs


def cn_day(day: str = "20260715", visit: int = 7, nationality: str = "중국") -> list[dict]:
    """허브 원본 모양의 하루치 43행 (가상 값)."""
    return [
        {"baseDate": day, "nationality": nationality, "city": e.city, "emd": e.emd_nm, "visitPop": str(visit)}
        for e in refs.emd().itertuples()
    ]


def test_하루치는_행정동_43행():
    day = bundle.aggregate_cn_day(cn_day(visit=7))
    assert day.dropped == {} and len(day.frame) == 43
    assert list(day.frame.columns) == ["date", "emd_cd", "visit"]
    assert (day.frame["visit"] == 7).all() and set(day.frame["date"]) == {"2026-07-15"}
    assert set(day.frame["emd_cd"]) == set(refs.emd()["emd_cd"])


def test_행이_없는_지역은_그_지역만_그날_뺀다():
    day = bundle.aggregate_cn_day([r for r in cn_day() if r["emd"] != "우도면"])
    udo = refs.emd().set_index("emd_nm").loc["우도면", "emd_cd"]
    assert day.dropped == {udo: "행 없음"} and len(day.frame) == 42


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        ([], "빈 날"),
        (cn_day("20260715") + cn_day("20260716"), "날짜가 여러 개"),
        (cn_day() + cn_day(nationality="일본"), "다른 국가"),
        ([{**cn_day()[0], "emd": "없는동"}], "모르는 행정동"),
        (cn_day() + cn_day()[:1], "두 번"),
    ],
)
def test_표가_이상하면_하루를_뺀다(rows, why):
    with pytest.raises(bundle.BundleError, match=why):
        bundle.aggregate_cn_day(rows)


def test_숫자가_아닌_값은_거부():
    rows = cn_day()
    rows[0]["visitPop"] = "많음"
    with pytest.raises(ValueError):
        bundle.aggregate_cn_day(rows)


def test_이어진_날짜_묶음():
    days = ["2025-04-02", "2025-04-01", "2025-04-03", "2025-05-31"]
    assert bundle.date_runs(days) == [("2025-04-01", "2025-04-03", 3), ("2025-05-31", "2025-05-31", 1)]
    assert bundle.date_runs([]) == []


def test_내장_중국인_방문인구는_표준_패널로_읽힌다():
    panel = bundle.load_pop("pop_visit_cn")
    assert list(panel.columns) == bundle.PANEL_COLUMNS
    assert set(panel["source_id"]) == {"hub:589"} and set(panel["grade"]) == {"O"}
    assert set(panel["metric_id"]) == {"pop_visit_cn"} and not panel["synthetic"].any()
    assert not panel.duplicated(["date", "emd_cd"]).any()
    assert (panel["value"] >= 0).all() and panel["emd_nm"].notna().all()
    m = bundle.manifest()["pop_cn"]
    assert panel["date"].nunique() == m["n_days"] and len(panel) == m["rows"]
    partial = pd.Series([p["date"] for p in m["partial"]], dtype=str).value_counts()
    per_day = panel.groupby("date")["emd_cd"].nunique()
    assert (per_day == 43 - pd.Series({d: partial.get(d.isoformat(), 0) for d in per_day.index})).all()


def test_기간은_내국인과_같고_빈_구간이_manifest와_맞는다():
    """허브가 내주지 않는 구간은 «가장 긴 기간»으로 자르지 않고 holes에 적음 (자르면 뒤 15개월이 빠짐)."""
    # 끝 날짜는 내국인과 같고, 첫날은 같거나 늦음: 내국인만 앞 기간(2019년~)을 먼저 넣었음 (2026-11-18)
    assert bundle.coverage(name="pop_cn")[1] == bundle.coverage()[1]
    assert bundle.coverage(name="pop_cn")[0] >= bundle.coverage()[0]
    m = bundle.manifest()["pop_cn"]
    start, end = bundle.coverage(name="pop_cn")
    assert m["n_days"] + len(m["missing_days"]) == (end - start).days + 1
    assert sum(h["days"] for h in m["holes"]) == len(m["missing_days"])
    have = set(bundle.load_pop("pop_visit_cn")["date"])
    for a, b in bundle.holes():
        assert not any(a <= d <= b for d in have)
    assert bundle.holes(name="pop") == []  # 내국인 묶음에는 빈 구간이 없음


def test_내국인_지표는_전과_같은_파일에서_읽는다():
    day = date(2024, 11, 30)
    assert set(bundle.load_pop("pop_visit", day, day)["source_id"]) == {"hub:583"}
    one = bundle.load_pop("pop_visit_cn", day, day)
    assert len(one) == 43 and set(one["period"]) == {"D"}


def test_받기는_국가를_골라_하루_한_번_부른다(monkeypatch, tmp_path):
    seen = []

    def fake(api, key, params, **kw):
        seen.append((api, params, kw))
        return {"totCnt": 43, "hasMore": False, "data": cn_day(params["startDate"])}

    monkeypatch.setattr(hub, "call", fake)
    budget = [5]
    assert hub.fetch_day("pop_cn", date(2026, 7, 15), "k-test", budget, tmp_path, waits=(2,)) == 43
    assert budget == [4] and len(seen) == 1
    api, params, kw = seen[0]
    assert api == hub.DATASETS["pop_cn"]["api"] and params["nationality"] == "중국" and kw == {"waits": (2,)}
    assert hub.dataset_name("hub:589") == "pop_cn"
    with (tmp_path / "pop_cn" / "20260715.csv").open(encoding="utf-8") as f:
        assert f.readline().strip() == "baseDate,nationality,city,emd,visitPop"


def test_허브가_못_내준_날은_파일을_만들지_않고_예산만_준다(monkeypatch, tmp_path):
    def broken(api, key, params, **kw):
        raise hub.HubError("허브 서버가 응답하지 않았습니다 (응답 번호 500)")

    monkeypatch.setattr(hub, "call", broken)
    budget = [5]
    with pytest.raises(hub.HubError):
        hub.fetch_day("pop_cn", date(2025, 4, 1), "k-test", budget, tmp_path)
    assert budget == [4] and not (tmp_path / "pop_cn" / "20250401.csv").exists()
