"""효과 판정 (estimate_effect → falsify, estimate_staggered).

판정 비율 시험은 반복이 적은 빠른 골든만 여기서 합니다.
"""

import time
from dataclasses import replace
from datetime import date, timedelta
from statistics import median

import pandas as pd
import pytest

from oreum.analysis.effect import (
    EffectInputError,
    Event,
    _locate,
    _temporal_windows,
    _verdict,
    _wide,
    estimate_effect,
    estimate_staggered,
    event_path,
    falsify,
)
from oreum.data import refs
from oreum.data.synthetic import Effect, SynthConfig, default_event, make_panel, to_monthly
from oreum.rules import default_rules

R = default_rules()
CFG = SynthConfig()


def _case(size=0.0, seed=0, **effect_kw):
    e = replace(default_event(CFG, size=size), **effect_kw)
    sp = make_panel(replace(CFG, effects=(e,)), seed)
    return sp, Event(e.targets, e.start, e.end)


_DEFAULT = object()


def _run(sp, ev, rules=R, rain=_DEFAULT):
    rain = sp.rain if rain is _DEFAULT else rain
    return falsify(sp.panel, estimate_effect(sp.panel, ev, rules), rules, rain)


def _rules(**placebo):
    return R.model_copy(update={"placebo": R.placebo.model_copy(update=placebo)})


def test_결과는_결정적이고_스키마를_지킨다():
    sp, ev = _case(0.15, seed=3)
    a, b = _run(sp, ev), _run(sp, ev)
    assert a.model_dump_json() == b.model_dump_json()
    assert a.route == "spatial" and a.n_placebo >= R.placebo.spatial_min_n
    assert len(a.comparison) == R.comparison.top_k
    targets_and_neighbors = {ev.targets[0], *refs.adjacency()[ev.targets[0]]}
    assert not {c.emd_cd for c in a.comparison} & targets_and_neighbors
    assert a.seed == R.seed and a.sign == "+"


def test_화면_그림의_경로는_판정과_같은_숫자를_낸다():
    """추이 그림이 판정과 다른 기준(조회 기간 평균)으로 그려져 결론의 %가 그림에 없었음 (2026-11-13).
    경로의 사건 기간 격차 평균이 effect_pct와 같고, 두 지수는 사건 직전 기준 기간 평균이 100."""
    for seed, size in ((3, 0.15), (5, -0.1), (8, 0.0)):
        sp, ev = _case(size, seed=seed)
        res = _run(sp, ev)
        path = event_path(sp.panel, ev, [c.emd_cd for c in res.comparison], R)
        inside = path[(path.index >= pd.Timestamp(ev.start)) & (path.index <= pd.Timestamp(ev.end))]
        assert inside["gap"].mean() == pytest.approx(res.effect_pct, abs=1e-3)
        base = path[path.index < pd.Timestamp(ev.start)]
        assert len(base) == R.windows.baseline_days
        assert base["target"].mean() == pytest.approx(100) and base["compare"].mean() == pytest.approx(100)
        assert base["gap"].mean() == pytest.approx(0, abs=1e-9)  # 요일을 맞추면 기준 기간 격차 평균은 0


def test_한_번_실행은_2초_안():
    sp, ev = _case(0.15)
    t = time.perf_counter()
    _run(sp, ev)
    assert time.perf_counter() - t < 2.0


@pytest.mark.golden_fast
def test_골든_E01_심은_효과_크기를_맞히고_대부분_잡아낸다():
    # 기본 시험 효과 +25% (2026-11-04 결정, 노션 «골든셋 설계» 1장 원칙에 따라 기록)
    results = [_run(*_case(0.25, seed=s)) for s in range(20)]
    assert 20 <= median(r.effect_pct for r in results) <= 30
    assert sum(r.verdict in ("strong", "weak") for r in results) >= 14  # 빠른 골든: 20회 중 70% (전체는 80%)


@pytest.mark.golden_fast
def test_골든_E02_효과가_없으면_강함이_드물다():
    results = [_run(*_case(0.0, seed=s)) for s in range(20)]
    assert sum(r.verdict == "strong" for r in results) <= 3
    assert abs(median(r.effect_pct for r in results)) < 3


@pytest.mark.golden_fast
def test_골든_E03_줄어든_효과는_부호가_음수():
    results = [_run(*_case(-0.25, seed=s)) for s in range(20)]
    assert sum(r.sign == "-" for r in results) >= 19


def test_사전_추세가_어긋나면_판단_불가():
    res = _run(*_case(0.0, seed=1, pretrend=0.4))
    assert res.verdict == "undecidable" and res.undecidable_reasons == ["PRETREND_FAIL"]
    assert res.pretrend is not None and not res.pretrend.passed


@pytest.mark.golden_fast
def test_골든_E04a_추세를_뺀_비교를_더하면_사전_추세를_더_잡는다():
    """효과용 비교 지역만 보면 추세를 따라가는 지역이 뽑혀 놓칩니다 (52%). combined는 66% (200회)."""
    old = R.model_copy(update={"verdict": R.verdict.model_copy(update={"pretrend_basis": "comparison"})})
    assert R.verdict.pretrend_basis == "combined"
    cases = [_case(0.0, seed=s, pretrend=0.2) for s in range(20)]
    new_hits = sum(_run(*c).verdict == "undecidable" for c in cases)
    old_hits = sum(_run(*c, rules=old).verdict == "undecidable" for c in cases)
    assert new_hits >= old_hits and new_hits >= 11  # 빠른 골든: 20회 중 55% 이상
    sp, ev = _case(0.25, seed=0)
    a, b = _run(sp, ev), _run(sp, ev, rules=old)  # 효과 추정은 같고 사전 추세 검사만 다름
    assert (a.effect_pct, a.z, a.p) == (b.effect_pct, b.z, b.p)


def test_강수_자료가_없으면_약함까지():
    sp, ev = _case(0.4, seed=0)
    res = _run(sp, ev, rain=None)
    assert res.rain.status == "missing" and "RAIN_MISSING" in res.downgrades
    assert res.verdict in {"weak", "none"}


def test_사건일에_비가_없으면_자동_통과_전부_비면_검사_불가():
    sp, ev = _case(0.4, seed=0)
    dry = sp.rain.assign(rain_mm=0.0)
    assert _run(sp, ev, rain=dry).rain.status == "no_rain_days"
    wet = sp.rain.assign(rain_mm=5.0)
    res = _run(sp, ev, rain=wet)
    assert res.rain.status == "all_rain_days" and "RAIN_ALL_DAYS" in res.downgrades
    assert res.verdict != "strong"


def test_비_온_날을_빼고_다시_계산한다():
    sp, ev = _case(0.15, seed=2, days=30)
    res = _run(sp, ev)
    assert res.rain.status == "done" and res.rain.rain_days_removed > 0
    assert res.rain.effect_pct_no_rain is not None


def test_공간_가짜_사건이_모자라면_시간_경로():
    sp, ev = _case(0.15, seed=4, days=14)
    res = _run(sp, ev, rules=_rules(spatial_min_n=100))
    assert res.route == "temporal"
    assert res.n_placebo == 31  # ⌊(225 − 14)/7⌋ + 1
    assert "TEMPORAL_CAP" in res.downgrades and res.verdict != "strong"


def test_시간_창_수는_길이에_따라_정해진다():
    for days, n in [(4, 32), (14, 31), (30, 28), (169, 9), (170, 8)]:
        ev = Event(("50130250",), CFG.start + timedelta(days=400), CFG.start + timedelta(days=399 + days))
        assert len(_temporal_windows(ev, R)) == n


def test_여러_지역_동시_시행은_묶어서_가짜_사건을_만든다():
    e = default_event(CFG, size=0.15)
    targets = (refs.emd_code("애월읍"), refs.emd_code("한림읍"))
    eff = replace(e, targets=targets)
    sp = make_panel(replace(CFG, effects=(eff,)), 0)
    ev = Event(targets, e.start, e.end)
    core = estimate_effect(sp.panel, ev, R)
    assert core.route == "multi" and all(len(u) == 2 for u in core.placebo_units)
    assert len(core.placebo_units) <= R.placebo.multi_region_draws
    res = falsify(sp.panel, core, R, sp.rain)
    assert res.route == "multi" and res.n_placebo >= R.placebo.spatial_min_n


def test_대상이_소표본이면_판단_불가():
    sp, ev = _case(0.0)
    p = sp.panel.copy()
    base = (p["emd_cd"] == ev.targets[0]) & (
        pd.to_datetime(p["date"]) >= pd.Timestamp(ev.start - timedelta(days=30))
    )
    p.loc[base & (pd.to_datetime(p["date"]) < pd.Timestamp(ev.start)), "value"] = 0.0
    res = falsify(p, estimate_effect(p, ev, R), R, sp.rain)
    assert res.verdict == "undecidable" and res.undecidable_reasons == ["TARGET_SMALL"]


def test_패널이_기간을_덮지_않으면_오류():
    sp, ev = _case(0.0)
    short = sp.panel[pd.to_datetime(sp.panel["date"]) >= pd.Timestamp(ev.start - timedelta(days=30))]
    with pytest.raises(EffectInputError, match="덮지 않습니다"):
        estimate_effect(short, ev, R)


@pytest.mark.parametrize(
    ("p", "rain", "route", "expect"),
    [
        (0.03, [], "spatial", ("strong", [])),
        (0.08, [], "spatial", ("weak", [])),
        (0.30, [], "spatial", ("none", [])),
        (0.03, ["RAIN_SHRINK"], "spatial", ("weak", ["RAIN_SHRINK"])),
        (0.08, ["RAIN_SIGN_FLIP"], "spatial", ("none", ["RAIN_SIGN_FLIP"])),
        (0.03, [], "temporal", ("weak", ["TEMPORAL_CAP"])),
        (0.03, ["RAIN_MISSING"], "spatial", ("weak", ["RAIN_MISSING"])),
        (0.03, ["RAIN_SHRINK"], "temporal", ("weak", ["RAIN_SHRINK", "TEMPORAL_CAP"])),
    ],
)
def test_판정과_하향_규칙(p, rain, route, expect):
    assert _verdict(p, R, rain, route) == expect


@pytest.mark.parametrize(
    ("p", "rain", "expect"),
    [
        (0.03, [], ("weak", ["PRETREND_BORDER"])),
        (0.08, [], ("none", ["PRETREND_BORDER"])),
        (0.30, [], ("none", [])),  # 이미 근거 없음이면 내릴 단계가 없음
        (0.03, ["RAIN_SHRINK"], ("none", ["PRETREND_BORDER", "RAIN_SHRINK"])),
    ],
)
def test_사전_추세_경계는_한_단계_내린다(p, rain, expect):
    assert _verdict(p, R, rain, "spatial", pretrend_border=True) == expect


def test_사전_추세_세_단계_표시():
    from oreum.report.render import pretrend_level
    from oreum.schema.results import Pretrend

    sp, ev = _case(0.25, seed=0)
    r = _run(sp, ev)
    warn, fail = R.verdict.pretrend_warn_p, R.verdict.pretrend_fail_p
    assert warn > fail  # 경계 구간이 켜져 있음
    assert pretrend_level(r.model_copy(update={"pretrend": Pretrend(p=0.5, passed=True)}), R) == "ok"
    assert pretrend_level(r.model_copy(update={"pretrend": Pretrend(p=warn, passed=True)}), R) == "border"
    assert pretrend_level(r.model_copy(update={"pretrend": Pretrend(p=0.05, passed=False)}), R) == "fail"


# 시차 시행·월 단위

COHORTS = [("구좌읍", 3), ("성산읍", 4), ("표선면", 5)]


def _staggered(size, seed=0):
    effects = tuple(Effect((refs.emd_code(n),), date(2024, m, 1), 30, size) for n, m in COHORTS)
    sp = make_panel(replace(CFG, effects=effects), seed)
    return sp, [Event(e.targets, e.start, e.end) for e in effects]


def test_시차_시행은_코호트를_가중평균해_판정한다():
    sp, cohorts = _staggered(0.15)
    res = estimate_staggered(sp.panel, cohorts, R, sp.rain)
    assert res.route == "staggered" and res.n_placebo >= R.placebo.spatial_min_n
    assert 10 <= res.effect_pct <= 20 and res.verdict in {"strong", "weak"}
    assert estimate_staggered(sp.panel, cohorts, R, sp.rain).model_dump_json() == res.model_dump_json()


def test_시차_시행_효과가_없으면_강함이_아니다():
    sp, cohorts = _staggered(0.0, seed=1)
    res = estimate_staggered(sp.panel, cohorts, R, sp.rain)
    assert res.verdict in {"none", "weak", "undecidable"} and abs(res.effect_pct) < 10


def test_시차_시행_가짜_배정이_모자라면_판단_불가():
    sp, cohorts = _staggered(0.15)
    res = estimate_staggered(sp.panel, cohorts, _rules(staggered_draws=10), sp.rain)
    assert res.verdict == "undecidable" and res.undecidable_reasons == ["FEW_PLACEBO"]


def _monthly(size=0.15, seed=0):
    e = Effect((refs.emd_code("대정읍"),), date(2024, 9, 1), 91, size)
    sp = make_panel(replace(CFG, effects=(e,)), seed)
    return to_monthly(sp.panel), Event(e.targets, date(2024, 9, 1), date(2024, 11, 30))


def test_월_단위는_공간_경로만_쓰고_강수는_해당_없음():
    m, ev = _monthly()
    core = estimate_effect(m, ev, R)
    assert core.grid.period == "M" and core.route == "spatial"
    res = falsify(m, core, R, rain=None)
    assert res.rain.status == "not_applicable" and "RAIN_MISSING" not in res.downgrades
    assert 8 <= res.effect_pct <= 20


def test_월_단위에서_공간_N이_모자라면_판단_불가():
    m, ev = _monthly()
    res = falsify(m, estimate_effect(m, ev, _rules(spatial_min_n=100)), _rules(spatial_min_n=100))
    assert res.route == "spatial" and res.undecidable_reasons == ["FEW_PLACEBO"]


def test_월_경계를_걸친_사건은_종료월까지_포함():
    m, _ = _monthly()
    ev = Event((refs.emd_code("대정읍"),), date(2024, 9, 20), date(2024, 10, 5))
    core = estimate_effect(m, ev, R)
    w = _wide(m)
    assert _locate(w, ev, core.grid)[1] == 2
