"""일 단위 효과 판정: estimate_effect(실제 사건) → falsify(가짜 사건·사전 추세·강수·판정).

방법은 docs/idea.md 4장, 기준값은 rules.yaml. 실제 사건과 가짜 사건은 똑같은 함수(_unit_effect)로 계산합니다.

- 지수: 사건 창 바로 앞 baseline_days일 평균 = 100
- 비교 지역: 대상·인접·(가짜 사건이면 그 지역·인접)과 소표본 지역을 뺀 곳 중,
  사건 전 corr_days일 지수 경로가 가장 가까운(차이 제곱평균이 작은) top_k곳. 화면에는 상관도 함께 보여 줍니다
- 격차: g(t) = 100 × (대상 지수 / 비교 지역 평균 지수 − 1)
- 효과(%) = 사건 기간 평균 [100 × (대상/비교 지수비 ÷ 기준 기간 같은 요일 평균 지수비 − 1)]
  z = 효과 / 같은 값의 기준 기간 표준편차. 요일을 맞추는 것은 지역마다 주말 효과가 달라서입니다
- p = (|z′| ≥ |z|인 가짜 사건 수 + 1) / (N + 1)
- 사전 추세: 공간은 사건 전 pretrend_days일, 시간은 직전 temporal_pretrend_weeks주의
  주 평균 격차 기울기를 가짜 사건 분포 안 순위로 봅니다

여러 지역 동시 시행(multi)은 대상 합계를 한 단위로 보고, 가짜 사건도 같은 수의 지역을 묶어 만듭니다.
시차 시행·월 단위·현황·이례성은 아직 없습니다 (다음 단계).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations
from math import comb

import numpy as np
import pandas as pd

from oreum.data import refs
from oreum.rules import Rules
from oreum.schema.common import Direction
from oreum.schema.results import (
    ComparisonRegion,
    EffectResult,
    Excluded,
    PlaceboSummary,
    Pretrend,
    RainCheck,
)

LEVELS = ["none", "weak", "strong"]  # 판정 단계 (하향은 왼쪽으로)


class EffectInputError(ValueError):
    """패널이 계획한 분석에 필요한 기간을 덮지 않음 등, 계산을 시작할 수 없는 입력."""


@dataclass(frozen=True)
class Event:
    targets: tuple[str, ...]  # 행정동 코드 (2곳 이상이면 multi)
    start: date
    end: date
    direction: Direction = "two"

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass
class EffectCore:
    """estimate_effect 결과. falsify가 이어서 씁니다. 패널 값은 담지 않고 위치·스칼라만."""

    event: Event
    route: str  # spatial | temporal | multi
    effect_pct: float | None
    z: float | None
    comparison: list[str]
    excluded: Excluded
    eligible: list[str]  # 소표본이 아닌 지역
    placebo_units: list[tuple[str, ...]]  # 공간 가짜 사건 후보 (비교 지역 3곳 미만은 falsify에서 뺌)
    undecidable: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 공통 계산


def _wide(panel: pd.DataFrame, col: str = "value") -> pd.DataFrame:
    """표준 패널 → 날짜 × 행정동 표 (빠진 날은 NaN, 날짜 빈칸도 채움)."""
    w = panel.pivot_table(index="date", columns="emd_cd", values=col, aggfunc="sum", dropna=False)
    w.index = pd.to_datetime(w.index)
    full = pd.date_range(w.index.min(), w.index.max(), freq="D")
    return w.reindex(full).sort_index(axis=1)


def _slice(w: pd.DataFrame, start: date, days: int) -> pd.DataFrame:
    s = pd.Timestamp(start)
    return w.loc[s : s + pd.Timedelta(days=days - 1)]


def _unit_series(w: pd.DataFrame, unit: tuple[str, ...]) -> pd.Series:
    return w[list(unit)].sum(axis=1, min_count=len(unit))


def _index(series: pd.DataFrame | pd.Series, base_start: date, base_days: int) -> pd.DataFrame | pd.Series:
    base = _slice(series, base_start, base_days).mean()
    return 100 * series / base


def _neighbors(unit: tuple[str, ...]) -> set[str]:
    adj = refs.adjacency()
    return set(unit).union(*(adj[c] for c in unit))


def _small_sample(panel: pd.DataFrame, base_start: date, rules: Rules) -> list[str]:
    """기준 기간에 소표본인 지역. 건수 칼럼이 있으면 건수, 없으면 값으로 봅니다 (값 기준은 정해지면)."""
    ss = rules.small_sample
    has_count = panel["count"].notna().any()
    w = _slice(_wide(panel, "count" if has_count else "value"), base_start, rules.windows.baseline_days)
    small = (w.fillna(0) == 0).mean() > ss.zero_share_max
    mean_min = ss.daily_count_mean_min if has_count else ss.value_daily_mean_min
    if mean_min is not None:
        small |= w.mean() < mean_min
    small |= w.std(ddof=1).fillna(0) == 0
    return sorted(small[small].index)


@dataclass(frozen=True)
class UnitResult:
    effect_pct: float
    z: float
    slope: float
    comparison: list[str]


def _unit_effect(
    w: pd.DataFrame,
    unit: tuple[str, ...],
    start: date,
    days: int,
    rules: Rules,
    *,
    candidates: list[str] | None = None,
    comparison: list[str] | None = None,
    pretrend_days: int | None = None,
    drop_days: pd.DatetimeIndex | None = None,
) -> UnitResult | None:
    """한 단위(실제·가짜 사건)의 효과·z·사전 추세 기울기.

    비교 지역이 min_regions 미만이거나 z를 못 구하면 None.
    comparison을 주면 그대로 쓰고(시간 경로), 아니면 candidates에서 경로가 가까운 top_k를 고릅니다.
    drop_days는 강수 민감도에서 빼는 날 (사건·기준 기간 모두).
    """
    win = rules.windows
    base_start = start - timedelta(days=win.baseline_days)
    if drop_days is not None:
        w = w.drop(index=w.index.intersection(drop_days))
    u = _index(_unit_series(w, unit), base_start, win.baseline_days)
    if comparison is None:
        corr_start = start - timedelta(days=win.corr_days)
        cand = [c for c in candidates or [] if c in w.columns]
        idx_c = _index(w[cand], base_start, win.baseline_days)
        # 경로가 가까운 순 (지수 차이의 제곱평균). 상관은 계절 폭이 큰 지역일수록 높게 나와
        # 그런 지역이 비교 지역으로 몰리고 효과가 한쪽으로 치우쳤습니다 (개발 기록 ⑤).
        diff = _slice(idx_c, corr_start, win.corr_days).sub(_slice(u, corr_start, win.corr_days), axis=0)
        rmse = np.sqrt((diff**2).mean()).dropna()
        ranked = sorted(rmse.items(), key=lambda kv: (kv[1], kv[0]))
        comparison = [c for c, _ in ranked[: rules.comparison.top_k]]
    if len(comparison) < rules.comparison.min_regions:
        return None
    c = _index(w[comparison], base_start, win.baseline_days).mean(axis=1)
    ratio = u / c
    g = 100 * (ratio - 1)
    # 요일 맞추기: 기준 기간의 같은 요일 격차와 비교합니다. 지역마다 주말 효과가 달라
    # 평일만 낀 사건이면 요일 구성만으로 격차가 생기기 때문입니다.
    base_ratio = _slice(ratio, base_start, win.baseline_days)
    dow_mean = base_ratio.groupby(base_ratio.index.day_of_week).mean()
    resid = 100 * (ratio / ratio.index.day_of_week.map(dow_mean).to_numpy() - 1)
    sd = _slice(resid, base_start, win.baseline_days).std(ddof=1)
    effect = _slice(resid, start, days).mean()
    if not np.isfinite(sd) or sd == 0 or not np.isfinite(effect):
        return None
    pt_days = pretrend_days or win.pretrend_days
    weeks = pt_days // 7
    pre = _slice(g, start - timedelta(days=weeks * 7), weeks * 7).to_numpy()
    weekly = np.nanmean(pre.reshape(weeks, 7), axis=1) if len(pre) == weeks * 7 else np.array([])
    ok = np.isfinite(weekly)
    slope = float(np.polyfit(np.arange(weeks)[ok], weekly[ok], 1)[0]) if ok.sum() >= 3 else np.nan
    return UnitResult(
        effect_pct=float(effect), z=float(effect / sd), slope=slope, comparison=list(comparison)
    )


def _placebo_units(pool: list[str], k: int, rules: Rules, seed: int) -> list[tuple[str, ...]]:
    """가짜 사건 지역 묶음. k=1이면 한 곳씩, k≥2면 C(m,k) ≤ draws면 전부, 넘으면 시드 고정으로 draws개."""
    if k == 1:
        return [(c,) for c in pool]
    draws = rules.placebo.multi_region_draws
    if comb(len(pool), k) <= draws:
        return list(combinations(pool, k))
    rng = np.random.default_rng(np.random.SeedSequence([seed, k]))
    seen: set[tuple[str, ...]] = set()
    while len(seen) < draws:
        seen.add(tuple(sorted(rng.choice(pool, k, replace=False))))
    return sorted(seen)


# ---------------------------------------------------------------- estimate_effect


def estimate_effect(panel: pd.DataFrame, event: Event, rules: Rules, seed: int | None = None) -> EffectCore:
    """소표본 제외 → 경로 확정 → 실제 사건의 효과·z (비교 지역은 한 번만 고르고 바꾸지 않음)."""
    if (panel["period"] != "D").any():
        raise EffectInputError("일 단위 패널만 지원합니다 (월 단위는 다음 단계)")
    seed = rules.seed if seed is None else seed
    win = rules.windows
    w = _wide(panel)
    need_from = event.start - timedelta(days=max(win.corr_days, win.pretrend_days))
    if w.index.min() > pd.Timestamp(need_from) or w.index.max() < pd.Timestamp(event.end):
        raise EffectInputError(f"패널이 {need_from}~{event.end}을 덮지 않습니다")
    unknown = [t for t in event.targets if t not in w.columns]
    if unknown:
        raise EffectInputError(f"패널에 없는 대상 지역: {unknown}")

    small = _small_sample(panel, event.start - timedelta(days=win.baseline_days), rules)
    eligible = [c for c in w.columns if c not in small]
    blocked = _neighbors(event.targets) if rules.comparison.exclude_neighbors else set(event.targets)
    excluded = Excluded(
        neighbors=sorted(blocked - set(event.targets)),
        small_sample=[c for c in small if c not in event.targets],
    )
    pool = [c for c in eligible if c not in blocked]
    k = len(event.targets)
    units = _placebo_units(pool, k, rules, seed)
    route = ("multi" if k > 1 else "spatial") if len(units) >= rules.placebo.spatial_min_n else "temporal"

    undecidable = []
    if set(event.targets) & set(small):
        undecidable.append("TARGET_SMALL")
    real = _unit_effect(w, event.targets, event.start, event.days, rules, candidates=pool)
    if real is None and not undecidable:
        undecidable.append("FEW_COMPARISON")
    return EffectCore(
        event=event,
        route=route,
        effect_pct=real.effect_pct if real else None,
        z=real.z if real else None,
        comparison=real.comparison if real else [],
        excluded=excluded,
        eligible=eligible,
        placebo_units=units,
        undecidable=undecidable,
    )


# ---------------------------------------------------------------- falsify


def _rank_p(real: float, placebo: np.ndarray, direction: Direction = "two") -> float:
    if direction == "up":
        hits = (placebo >= real).sum()
    elif direction == "down":
        hits = (placebo <= real).sum()
    else:
        hits = (np.abs(placebo) >= abs(real)).sum()
    return float((hits + 1) / (len(placebo) + 1))


def _temporal_windows(event: Event, rules: Rules) -> list[date]:
    """시간 대체 검정 창의 시작일. 실제 사건 창·기준 기간과 겹치지 않고, 직전 12주를 확보하는 창만."""
    p, win = rules.placebo, rules.windows
    latest = event.start - timedelta(days=win.baseline_days + event.days)
    earliest = event.start - timedelta(days=p.temporal_lookback_days - p.temporal_pretrend_weeks * 7)
    out, a = [], latest
    while a >= earliest:
        out.append(a)
        a -= timedelta(days=p.temporal_step_days)
    return out


def _rain_check(
    w: pd.DataFrame, core: EffectCore, rules: Rules, rain: pd.DataFrame | None
) -> tuple[RainCheck, list[str]]:
    """강수 1mm 이상인 날을 사건·기준 기간에서 빼고 다시 계산. 돌려주는 두 번째 값은 하향 코드."""
    if rain is None or rain.empty:
        return RainCheck(status="missing"), ["RAIN_MISSING"]
    ev = core.event
    stations = {refs.emd_to_observatory()[t] for t in ev.targets}
    r = rain[rain["stn_id"].isin(stations)].assign(date=lambda d: pd.to_datetime(d["date"]))
    wet_days = pd.DatetimeIndex(sorted(set(r.loc[r["rain_mm"] >= rules.rain.rain_mm, "date"])))
    event_days = pd.date_range(ev.start, ev.end, freq="D")
    base_days = pd.date_range(
        ev.start - timedelta(days=rules.windows.baseline_days), periods=rules.windows.baseline_days
    )
    covered = set(r["date"])
    if not set(event_days) | set(base_days) <= covered:
        return RainCheck(status="missing"), ["RAIN_MISSING"]
    wet_event = event_days.intersection(wet_days)
    if len(wet_event) == 0:
        return RainCheck(status="no_rain_days"), []
    if len(wet_event) == len(event_days):
        return RainCheck(status="all_rain_days", rain_days_removed=len(wet_event)), ["RAIN_ALL_DAYS"]
    drop = wet_days.intersection(event_days.union(base_days))
    dry = _unit_effect(w, ev.targets, ev.start, ev.days, rules, comparison=core.comparison, drop_days=drop)
    if dry is None:
        return RainCheck(status="missing"), ["RAIN_MISSING"]
    codes = []
    if np.sign(dry.effect_pct) != np.sign(core.effect_pct):
        codes.append("RAIN_SIGN_FLIP")
    elif abs(dry.effect_pct) < rules.rain.shrink_ratio * abs(core.effect_pct):
        codes.append("RAIN_SHRINK")
    check = RainCheck(status="done", effect_pct_no_rain=round(dry.effect_pct, 4), rain_days_removed=len(drop))
    return check, codes


def _verdict(p: float, rules: Rules, rain_codes: list[str], route: str) -> tuple[str, list[str]]:
    """p → 단계, 강수 하향(한 단계), 상한(시간 경로·강수 없음·사건일 전부 비)을 차례로 적용."""
    v = rules.verdict
    level = "strong" if p <= v.strong_p else "weak" if p <= v.weak_p else "none"
    applied = [c for c in rain_codes if c in ("RAIN_SIGN_FLIP", "RAIN_SHRINK")]
    if applied and level != "none":
        level = LEVELS[LEVELS.index(level) - 1]
    caps = {c: rules.rain.missing_cap for c in rain_codes if c in ("RAIN_MISSING", "RAIN_ALL_DAYS")}
    if route == "temporal":
        caps["TEMPORAL_CAP"] = v.temporal_cap
    for code, cap in caps.items():
        applied.append(code)
        if cap in LEVELS and LEVELS.index(level) > LEVELS.index(cap):
            level = cap
    return level, applied


def falsify(
    panel: pd.DataFrame,
    core: EffectCore,
    rules: Rules,
    rain: pd.DataFrame | None = None,
    seed: int | None = None,
) -> EffectResult:
    """가짜 사건 분포로 p·사전 추세를 구하고, 강수 민감도와 판정 규칙을 적용합니다."""
    seed = rules.seed if seed is None else seed
    ev, w = core.event, _wide(panel)
    base = {
        "route": core.route,
        "comparison": _comparison_out(core.comparison, w, ev, rules),
        "excluded": core.excluded,
        "seed": seed,
    }
    if core.undecidable or core.effect_pct is None:
        return EffectResult(
            **base, n_placebo=0, rain=RainCheck(status="missing"), verdict="undecidable",
            undecidable_reasons=core.undecidable or ["FEW_COMPARISON"],
            effect_pct=_round(core.effect_pct), z=_round(core.z),
        )  # fmt: skip

    p_cfg = rules.placebo
    if core.route == "temporal":
        pt_days = p_cfg.temporal_pretrend_weeks * 7
        real = _unit_effect(
            w, ev.targets, ev.start, ev.days, rules, comparison=core.comparison, pretrend_days=pt_days
        )
        sims = [
            _unit_effect(w, ev.targets, a, ev.days, rules, comparison=core.comparison, pretrend_days=pt_days)
            for a in _temporal_windows(ev, rules)
        ]
        min_n = p_cfg.temporal_min_n
    else:
        real = _unit_effect(w, ev.targets, ev.start, ev.days, rules, comparison=core.comparison)
        blocked = _neighbors(ev.targets)
        sims = []
        for unit in core.placebo_units:
            cand = [c for c in core.eligible if c not in blocked and c not in _neighbors(unit)]
            sims.append(_unit_effect(w, unit, ev.start, ev.days, rules, candidates=cand))
        min_n = p_cfg.spatial_min_n
    sims = [s for s in sims if s is not None]
    if real is None or len(sims) < min_n:
        return EffectResult(
            **base, n_placebo=len(sims), rain=RainCheck(status="missing"), verdict="undecidable",
            undecidable_reasons=["FEW_PLACEBO"], effect_pct=_round(core.effect_pct), z=_round(core.z),
        )  # fmt: skip

    z_sim = np.array([s.z for s in sims])
    p = _rank_p(core.z, z_sim, ev.direction if rules.verdict.tails == "one" else "two")
    slopes = np.array([s.slope for s in sims if np.isfinite(s.slope)])
    pt_p = _rank_p(real.slope, slopes) if np.isfinite(real.slope) and len(slopes) else 1.0
    pretrend = Pretrend(p=round(pt_p, 4), passed=pt_p > rules.verdict.pretrend_fail_p)
    rain_check, rain_codes = _rain_check(w, core, rules, rain)
    summary = PlaceboSummary(
        max_abs=round(float(np.abs(z_sim).max()), 4),
        rank=int((np.abs(z_sim) > abs(core.z)).sum()) + 1,
    )
    common = {
        **base, "effect_pct": _round(core.effect_pct), "sign": _sign(core.effect_pct), "z": _round(core.z),
        "p": round(p, 4), "n_placebo": len(sims), "placebo_z_summary": summary, "pretrend": pretrend,
        "rain": rain_check, "limitations": _limitations(core, rain_check),
    }  # fmt: skip
    if not pretrend.passed:
        return EffectResult(**common, verdict="undecidable", undecidable_reasons=["PRETREND_FAIL"])
    verdict, downgrades = _verdict(p, rules, rain_codes, core.route)
    return EffectResult(**common, verdict=verdict, downgrades=downgrades)


def _comparison_out(codes: list[str], w: pd.DataFrame, ev: Event, rules: Rules) -> list[ComparisonRegion]:
    """비교 지역과 사건 전 상관 (화면 표시용)."""
    if not codes:
        return []
    win = rules.windows
    base_start = ev.start - timedelta(days=win.baseline_days)
    u = _index(_unit_series(w, ev.targets), base_start, win.baseline_days)
    corr_start = ev.start - timedelta(days=win.corr_days)
    idx = _index(w[codes], base_start, win.baseline_days)
    r = _slice(idx, corr_start, win.corr_days).corrwith(_slice(u, corr_start, win.corr_days))
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    return [
        ComparisonRegion(emd_cd=c, emd_nm=names[c], corr=round(float(np.clip(r[c], -1, 1)), 4)) for c in codes
    ]


def _limitations(core: EffectCore, rain: RainCheck) -> list[str]:
    out = []
    if core.route == "temporal":
        out.append("비교할 수 있는 지역이 적어 같은 지역의 과거 기간과 비교했습니다 (판정 상한: 약함)")
    if rain.status == "missing":
        out.append("강수 자료가 없어 비 온 날 민감도를 확인하지 못했습니다 (판정 상한: 약함)")
    if rain.status == "all_rain_days":
        out.append("사건 기간 내내 비가 와 민감도를 확인할 수 없습니다 (판정 상한: 약함)")
    if core.excluded.small_sample:
        out.append(f"표본이 작은 지역 {len(core.excluded.small_sample)}곳은 비교에서 뺐습니다")
    return out


def _round(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(float(x), nd)


def _sign(x: float) -> str:
    return "+" if x > 0 else "-" if x < 0 else "0"
