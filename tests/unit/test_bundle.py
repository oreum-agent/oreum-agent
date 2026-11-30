from datetime import date

import pandas as pd
import pytest

from oreum.config import HUB_BUNDLE_DIR
from oreum.data import bundle, refs

GENDERS = ["남", "여"]
AGES = ["10세미만", "10대", "20대", "30대", "40대", "50대", "60대", "70대이상"]


def raw_day(day: str = "20241130", visit: float = 1.0) -> list[dict]:
    """허브 원본 모양의 하루치 688행 (가상 값)."""
    return [
        {"baseDate": day, "city": e.city, "emd": e.emd_nm, "gender": g, "ageGroup": a,
         "resdPop": "2", "workPop": "0", "visitPop": str(visit)}
        for e in refs.emd().itertuples()
        for g in GENDERS
        for a in AGES
    ]  # fmt: skip


def test_하루치는_행정동_43행으로_합쳐진다():
    day = bundle.aggregate_pop_day(raw_day(visit=1.5))
    out = day.frame
    assert day.dropped == {}
    assert len(out) == 43
    assert (out["visit"] == 1.5 * 16).all()  # 성별 2 × 연령대 8
    assert (out["resident"] == 32).all()
    assert set(out["date"]) == {"2024-11-30"}
    assert set(out["emd_cd"]) == set(refs.emd()["emd_cd"])


def test_한_지역의_칸이_빠지면_그_지역만_그날_뺀다():
    """전에는 행 수(688)만 보고 하루를 통째로 버려, 추자면 한 칸 때문에 43곳을 다 잃었음 (2026-11-10)."""
    rows = [
        r
        for r in raw_day()
        if not (r["emd"] == "추자면" and r["gender"] == "여" and r["ageGroup"] == "10세미만")
    ]
    day = bundle.aggregate_pop_day(rows)
    chuja = refs.emd().set_index("emd_nm").loc["추자면", "emd_cd"]
    assert day.dropped == {chuja: "여 10세미만 칸 없음"}
    assert len(day.frame) == 42 and chuja not in set(day.frame["emd_cd"])


def test_한_지역의_행이_아예_없으면_그_지역만_뺀다():
    rows = [r for r in raw_day() if r["emd"] != "우도면"]
    day = bundle.aggregate_pop_day(rows)
    assert list(day.dropped.values()) == ["행 없음"] and len(day.frame) == 42


def test_모든_지역에서_칸이_빠지거나_나이대가_통째로_없거나_같은_칸이_두_번이면_하루를_뺀다():
    """지역마다 따로 보면 «한 칸 없음»이 43번 나오거나 «다 있음»으로 보일 수 있어, 표 전체로도 봄."""
    no_girls = [r for r in raw_day() if not (r["ageGroup"] == "10세미만" and r["gender"] == "여")]
    with pytest.raises(bundle.BundleError, match="모든 행정동"):
        bundle.aggregate_pop_day(no_girls)
    with pytest.raises(bundle.BundleError, match="칸 14개"):
        bundle.aggregate_pop_day([r for r in raw_day() if r["ageGroup"] != "10세미만"])
    with pytest.raises(bundle.BundleError, match="두 번"):
        bundle.aggregate_pop_day([*raw_day(), raw_day()[0]])


def test_모르는_행정동은_거부():
    rows = raw_day()
    rows[0]["emd"] = "없는동"
    with pytest.raises(bundle.BundleError, match="모르는 행정동"):
        bundle.aggregate_pop_day(rows)


def test_날짜가_섞이면_거부():
    rows = raw_day()
    rows[0]["baseDate"] = "20241201"
    with pytest.raises(bundle.BundleError, match="날짜"):
        bundle.aggregate_pop_day(rows)


def test_빠진_날짜_찾기():
    assert bundle.missing_days(["2024-01-01", "2024-01-04", "2024-01-02"]) == ["2024-01-03"]
    assert bundle.missing_days([]) == []


needs_bundle = pytest.mark.skipif(
    not (HUB_BUNDLE_DIR / bundle.POP_FILE).exists(), reason="내장 유동인구가 아직 없음"
)


@needs_bundle
def test_내장_유동인구는_표준_패널로_읽힌다():
    panel = bundle.load_pop("pop_visit")
    assert list(panel.columns) == bundle.PANEL_COLUMNS
    assert set(panel["grade"]) == {"O"} and set(panel["source_id"]) == {"hub:583"}
    per_day = panel.groupby("date")["emd_cd"].nunique()
    partial = pd.Series([p["date"] for p in bundle.manifest()["pop"]["partial"]]).value_counts()
    want = 43 - pd.Series({d: partial.get(d.isoformat(), 0) for d in per_day.index})
    assert (per_day == want).all()  # 그날만 뺀 행정동(manifest의 partial)과 데이터가 같음
    assert not panel.duplicated(["date", "emd_cd"]).any()
    assert (panel["value"] >= 0).all()
    assert panel["emd_nm"].notna().all()


@needs_bundle
def test_기간이_manifest와_맞고_빠진_날이_적혀_있다():
    start, end = bundle.coverage()
    panel = bundle.load_pop("pop_visit")
    assert panel["date"].min() == start and panel["date"].max() == end
    m = bundle.manifest()["pop"]
    expected_days = (end - start).days + 1 - len(m["missing_days"])
    assert panel["date"].nunique() == m["n_days"] == expected_days


@needs_bundle
def test_기간_자르기():
    start, _ = bundle.coverage()
    panel = bundle.load_pop("pop_resident", start=start, end=start)
    assert len(panel) == 43 and set(panel["metric_id"]) == {"pop_resident"}


@needs_bundle
def test_2024_방어축제_주말에_대정읍_방문인구가_평일보다_많다():
    """실데이터 상식 검사: 축제 토·일(11.30, 12.1)이 직전 평일 평균보다 많아야 한다."""
    start, end = bundle.coverage()
    if not (start <= date(2024, 11, 18) and end >= date(2024, 12, 1)):
        pytest.skip("내장 기간에 2024 방어축제가 없음")
    p = bundle.load_pop("pop_visit", start=date(2024, 11, 18), end=date(2024, 12, 1))
    d = p[p["emd_nm"] == "대정읍"].set_index("date")["value"]
    weekdays = d[[day for day in d.index if day.weekday() < 5 and day < date(2024, 11, 28)]].mean()
    assert d[date(2024, 11, 30)] > weekdays * 1.3
    assert d[date(2024, 12, 1)] > weekdays * 1.3


def test_모르는_지표는_거부():
    with pytest.raises(KeyError):
        bundle.load_pop("card_amt")


def test_표준_패널_칼럼은_데이터_설계와_같다():
    expected = [
        "period",
        "date",
        "emd_cd",
        "emd_nm",
        "metric_id",
        "value",
        "count",
        "source_id",
        "grade",
        "synthetic",
    ]
    assert expected == bundle.PANEL_COLUMNS
    assert isinstance(pd.DataFrame(columns=bundle.PANEL_COLUMNS), pd.DataFrame)


def test_내장_강수는_관측소_4곳_매일():
    cov = bundle.rain_coverage()
    assert cov is not None and cov[0] <= date(2023, 11, 1) and cov[1] >= date(2024, 12, 31)
    r = bundle.load_rain(date(2024, 11, 28), date(2024, 12, 1))
    assert list(r.columns) == ["date", "stn_id", "rain_mm"]
    assert sorted(r["stn_id"].unique()) == sorted(set(refs.emd_to_observatory().values()))
    assert len(r) == 4 * 4 and (r["rain_mm"] >= 0).all()
    assert bundle.load_rain(cov[0], cov[1] + pd.Timedelta(days=1)) is None  # 기간을 못 덮으면 없음
    m = bundle.manifest()["rain"]
    assert m["rows"] == 4 * ((cov[1] - cov[0]).days + 1) and "기상청" in m["source"]


def test_나눠_받아_떨어진_날은_내장_기간에_넣지_않는다():
    """2025년을 뒤쪽부터 받았을 때 빈 몇 달까지 «내장 데이터 기간»으로 보이던 것 (2026-11-10)."""
    from oreum.data.bundle import MAX_GAP_DAYS, continuous_span

    old = [d.strftime("%Y-%m-%d") for d in pd.date_range("2024-11-01", "2024-12-31")]
    later = [d.strftime("%Y-%m-%d") for d in pd.date_range("2025-11-19", "2025-12-31")]  # 더 짧은 조각
    assert continuous_span(old + later) == ("2024-11-01", "2024-12-31")
    # 검사에서 뺀 날처럼 며칠 비는 것은 이어진 것으로 봄
    short_gap = old[:10] + old[10 + MAX_GAP_DAYS :]
    assert continuous_span(short_gap) == ("2024-11-01", "2024-12-31")
    long_gap = old[:10] + old[11 + MAX_GAP_DAYS :]
    assert continuous_span(long_gap) == ("2024-11-19", "2024-12-31")  # 떨어진 조각 가운데 긴 쪽
    assert continuous_span([]) is None


def test_앞쪽에_떨어진_조각이_있어도_가장_긴_기간을_묶는다():
    """제주 전체가 예년 여름만 받아 캐시 앞쪽에 62일 조각이 생김. «첫날부터»로 묶으면 내장이 62일로 줄었음."""
    from oreum.data.bundle import continuous_span

    def days(a, b):
        return [d.strftime("%Y-%m-%d") for d in pd.date_range(a, b)]

    summers = days("2021-07-01", "2021-08-31") + days("2022-07-01", "2022-08-31")
    assert continuous_span(summers + days("2023-07-01", "2026-08-31")) == ("2023-07-01", "2026-08-31")
    assert continuous_span(summers) == ("2022-07-01", "2022-08-31")  # 길이가 같으면 뒤쪽


def test_지금_내장_묶음은_빠진_날이_길게_이어지지_않는다():
    """manifest의 빠진 날이 MAX_GAP_DAYS보다 길게 이어지면 묶을 때 끊겼어야 함."""
    from oreum.data.bundle import MAX_GAP_DAYS, manifest

    missing = sorted(pd.Timestamp(d) for d in manifest()["pop"]["missing_days"])
    run = longest = 0
    for a, b in zip([None, *missing], missing, strict=False):
        run = run + 1 if a is not None and (b - a).days == 1 else 1
        longest = max(longest, run)
    assert longest <= MAX_GAP_DAYS
