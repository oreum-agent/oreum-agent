"""가상 패널 생성기와 센터 가상 데이터."""

from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from oreum.config import SYNTHETIC_DIR
from oreum.data import refs
from oreum.data.bundle import PANEL_COLUMNS
from oreum.data.synthetic import Effect, SynthConfig, default_event, make_panel, to_monthly
from oreum.data.synthetic_center import POS_ID, bjd_codes, make_pos, pos_biz
from oreum.spec import get_spec

CFG = SynthConfig()
EVENT = default_event(CFG)
TARGET = EVENT.targets[0]


def _wide(cfg: SynthConfig, seed: int = 0) -> pd.DataFrame:
    p = make_panel(cfg, seed).panel
    return p.pivot(index="date", columns="emd_cd", values="value")


def test_패널은_표준_칼럼_43곳_730일():
    p = make_panel(CFG, 0).panel
    assert list(p.columns) == PANEL_COLUMNS
    assert len(p) == 43 * 730
    assert set(p["emd_cd"]) == set(refs.emd()["emd_cd"])
    assert p["synthetic"].all() and (p["period"] == "D").all() and p["count"].isna().all()
    assert (p["value"] > 0).all()


def test_같은_시드는_바이트까지_같고_다른_시드는_다르다():
    a, b = make_panel(CFG, 7), make_panel(CFG, 7)
    assert a.panel.to_csv() == b.panel.to_csv() and a.rain.to_csv() == b.rain.to_csv()
    assert not make_panel(CFG, 8).panel["value"].equals(a.panel["value"])


def test_효과는_대상_지역_사건_기간에만_정확히_곱해진다():
    base = _wide(replace(CFG, effects=(EVENT,)))
    hit = _wide(replace(CFG, effects=(replace(EVENT, size=0.15),)))
    in_event = (base.index >= EVENT.start) & (base.index <= EVENT.end)
    ratio = hit / base
    assert np.allclose(ratio.loc[in_event, TARGET], 1.15, atol=1e-4)
    assert (ratio.loc[~in_event, TARGET] == 1).all()
    assert (ratio.drop(columns=TARGET) == 1).all().all()


def test_비_온_날에만_효과():
    sp = make_panel(replace(CFG, effects=(replace(EVENT, size=0.15, rain_only=True, days=60),)), 3)
    base = _wide(replace(CFG, effects=(replace(EVENT, days=60),)), 3)
    hit = sp.panel.pivot(index="date", columns="emd_cd", values="value")
    stn = refs.emd_to_observatory()[TARGET]
    rain = sp.rain[sp.rain["stn_id"] == stn].set_index("date")["rain_mm"]
    days = [EVENT.start + timedelta(days=i) for i in range(60)]
    ratio = (hit.loc[days, TARGET] / base.loc[days, TARGET]).round(3)
    wet = rain.loc[days] >= 1.0
    assert wet.any() and (~wet).any()
    assert (ratio[wet.to_numpy()] == 1.15).all() and (ratio[~wet.to_numpy()] == 1.0).all()


def test_사전_추세는_사건_전_182일에_걸쳐_늘어난다():
    base = _wide(replace(CFG, effects=(EVENT,)))
    trend = _wide(replace(CFG, effects=(replace(EVENT, pretrend=0.2),)))
    r = (trend / base)[TARGET]
    before = EVENT.start - timedelta(days=183)
    assert r.loc[before] == 1
    assert r.loc[EVENT.start - timedelta(days=91)] == pytest.approx(1.1, abs=0.002)
    assert r.loc[EVENT.end] == pytest.approx(1.2, abs=1e-4)


def test_시차_시행은_효과_여러_개():
    cohorts = tuple(
        Effect(targets=(refs.emd_code(n),), start=date(2024, m, 1), days=30, size=0.15)
        for n, m in [("구좌읍", 3), ("성산읍", 4), ("표선면", 5)]
    )
    base = _wide(replace(CFG, effects=tuple(replace(e, size=0.0) for e in cohorts)))
    hit = _wide(replace(CFG, effects=cohorts))
    for e in cohorts:
        code = e.targets[0]
        assert (hit.loc[e.start, code] / base.loc[e.start, code]) == pytest.approx(1.15, abs=1e-4)
        assert hit.loc[e.start - timedelta(days=1), code] == base.loc[e.start - timedelta(days=1), code]


def test_기간_밖_사건은_거부():
    with pytest.raises(ValueError, match="패널 기간"):
        make_panel(replace(CFG, effects=(replace(EVENT, start=CFG.end),)), 0)


def test_통계적_성질():
    sp = make_panel(CFG, 11)
    wide = sp.panel.pivot(index="date", columns="emd_cd", values="value")
    wet = sp.rain.assign(wet=sp.rain["rain_mm"] >= 1).groupby("stn_id")["wet"].mean()
    assert wet.between(0.25, 0.35).all()  # 관측소별 강수일 약 30%
    dow = pd.to_datetime(wide.index).day_of_week
    assert (wide[dow >= 5].mean() > wide[dow < 5].mean()).all()  # 주말이 더 많음
    lag1 = np.log(wide).diff(7).apply(lambda s: s.autocorr(1))  # 요일을 지운 뒤 하루 자기상관
    assert lag1.median() > 0.2


def test_고변동_지역은_잡음이_크다():
    cfg = replace(CFG, high_var=(TARGET,), scales={TARGET: 30_000})
    wide = _wide(cfg, 5)
    sd = np.log(wide).diff(7).std()
    assert sd[TARGET] > 2 * sd.drop(TARGET).median()
    assert wide[TARGET].mean() == pytest.approx(30_000, rel=0.35)


def test_결측일은_행이_빠진다():
    p = make_panel(replace(CFG, missing_frac=0.05), 0).panel
    assert 0.03 < 1 - len(p) / (43 * 730) < 0.07


def test_월_집계는_합계():
    p = make_panel(CFG, 0).panel
    m = to_monthly(p)
    assert list(m.columns) == PANEL_COLUMNS and (m["period"] == "M").all()
    assert len(m) == 43 * 24
    assert m["value"].sum() == pytest.approx(p["value"].sum())
    jan = m[(m["date"] == date(2023, 1, 1)) & (m["emd_cd"] == TARGET)]["value"].item()
    assert jan == pytest.approx(p[(p["emd_cd"] == TARGET) & (p["date"] < date(2023, 2, 1))]["value"].sum())


# 센터 가상 데이터 (외식업 포스)


@pytest.fixture(scope="module")
def pos() -> dict[str, pd.DataFrame]:
    return make_pos("2026-01", 3, 20261120)


def test_포스는_명세서_칼럼_순서와_지문을_따른다(pos):
    spec = get_spec(POS_ID)
    for df in pos.values():
        assert list(df.columns) == [c.en for c in spec.columns]
        assert set(spec.fingerprint) <= set(df.columns)
    assert list(pos) == ["202601", "202602", "202603"]
    jan = pos["202601"]
    assert set(jan["base_year_month"]) == {"202601"} and set(jan["pt_month"]) == {"1"}


def test_포스_코드는_참조표와_맞는다(pos):
    jan = pos["202601"]
    bjd = bjd_codes()
    names = set(zip(bjd["city"], bjd["bjd_nm"], strict=True))
    assert set(zip(jan["city_nm"], jan["bjd_nm"], strict=True)) <= names
    assert set(jan["biz_small_cd"]) <= set(pos_biz()["biz_small_cd"])
    assert jan["bjd_cd"].str.fullmatch(r"501[13]\d{4}").all()
    assert not jan.duplicated(["bjd_nm", "city_nm", "biz_small_cd"]).any()


def test_포스_값은_정수이고_10_미만_칸이_있다(pos):
    for df in pos.values():
        assert (df["use_cnt"] >= 1).all() and (df["store_cnt"] >= 1).all() and (df["sale_amt"] > 0).all()
        small = (df["use_cnt"] < 10).mean()
        assert 0.01 < small < 0.10  # 반출 점검 G-04·G-05 시연용
    aewol = pos["202601"].query("bjd_nm == '애월읍'")
    assert len(aewol) >= 20


def test_포스는_결정적():
    assert make_pos("2026-01", 2, 1)["202602"].equals(make_pos("2026-01", 2, 1)["202602"])


def test_레포의_가상_파일은_명세_칼럼과_같다():
    files = sorted((SYNTHETIC_DIR / "center" / "1-19").glob("*_가상.csv"))
    assert len(files) == 18
    cols = [c.en for c in get_spec(POS_ID).columns]
    for f in files:
        assert list(pd.read_csv(f, nrows=0, encoding="utf-8").columns) == cols
