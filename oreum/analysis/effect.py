"""효과 판정: estimate_effect(실제 사건) → falsify(가짜 사건·사전 추세·강수·판정).

시차 시행은 estimate_staggered 하나로 판정까지 합니다.

방법은 docs/idea.md 4장, 기준값은 rules.yaml. 실제 사건과 가짜 사건은 똑같은 함수(_unit_effect)로 계산합니다.
일(D)·월(M) 단위 모두 «기간 칸 위치»로 계산합니다. 월 단위는 기준 6개월, 비교 12개월, 사전 추세 12개월입니다.

- 지수: 사건 창 바로 앞 기준 기간 평균 = 100
- 비교 지역: 대상·인접·(가짜 사건이면 그 지역·인접)과 소표본 지역을 뺀 곳 중,
  사건 전 비교 기간 지수 경로가 가장 가까운(차이 제곱평균이 작은) top_k곳. 화면에는 상관도 함께 보여 줍니다
- 격차: g(t) = 100 × (대상 지수 / 비교 지역 평균 지수 − 1)
- 효과(%) = 사건 기간 평균 [100 × (대상/비교 지수비 ÷ 기준 기간 같은 요일 평균 지수비 − 1)]
  z = 효과 / 같은 값의 기준 기간 표준편차.
  요일을 맞추는 것은 지역마다 주말 효과가 달라서입니다 (월 단위는 요일 없음)
- p = (|z′| ≥ |z|인 가짜 사건 수 + 1) / (N + 1)
- 사전 추세: 공간은 사건 전 사전 추세 기간, 시간은 직전 temporal_pretrend_weeks주의
  주(월 단위는 월) 평균 격차 기울기를 가짜 사건 분포 안 순위로 봅니다

여러 지역 동시 시행(multi)은 대상 합계를 한 단위로 보고, 가짜 사건도 같은 수의 지역을 묶어 만듭니다.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field, replace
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
RAIN_DOWN = ("RAIN_SIGN_FLIP", "RAIN_SHRINK")  # 한 단계 하향
RAIN_CAP = ("RAIN_MISSING", "RAIN_ALL_DAYS")  # 상한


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


@dataclass(frozen=True)
class Grid:
    """기간 단위별 창 길이 (칸 수). block은 사전 추세에서 평균 내는 칸 수 (일 단위는 주 = 7)."""

    period: str
    baseline: int
    corr: int
    pretrend: int
    block: int

    @classmethod
    def of(cls, period: str, rules: Rules) -> Grid:
        w = rules.windows
        if period == "D":
            return cls("D", w.baseline_days, w.corr_days, w.pretrend_days, 7)
        return cls("M", w.baseline_months, w.corr_months, w.pretrend_months, 1)


@dataclass
class EffectCore:
    """estimate_effect 결과. falsify가 이어서 씁니다. 패널 값은 담지 않고 위치·스칼라만."""

    event: Event
    grid: Grid
    route: str  # spatial | temporal | multi
    effect_pct: float | None
    z: float | None
    comparison: list[str]
    excluded: Excluded
    eligible: list[str]  # 소표본이 아닌 지역
    placebo_units: list[tuple[str, ...]]  # 공간 가짜 사건 후보 (비교 지역 3곳 미만은 falsify에서 뺌)
    undecidable: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 공통 계산


def _period_of(panel: pd.DataFrame) -> str:
    periods = set(panel["period"])
    if len(periods) != 1 or not periods <= {"D", "M"}:
        raise EffectInputError(f"패널의 기간 단위가 하나가 아닙니다: {sorted(periods)}")
    return periods.pop()


def _wide(panel: pd.DataFrame, col: str = "value") -> pd.DataFrame:
    """표준 패널 → 기간 × 행정동 표 (빠진 칸은 NaN, 기간 빈칸도 채움)."""
    w = panel.pivot_table(index="date", columns="emd_cd", values=col, aggfunc="sum", dropna=False)
    w.index = pd.to_datetime(w.index)
    freq = "D" if _period_of(panel) == "D" else "MS"
    full = pd.date_range(w.index.min(), w.index.max(), freq=freq)
    return w.reindex(full).sort_index(axis=1)


def _locate(w: pd.DataFrame, ev: Event, grid: Grid) -> tuple[int, int]:
    """사건의 (시작 칸 위치, 칸 수). 월 단위는 시작·종료가 걸친 달 전체."""
    if grid.period == "D":
        start, n = pd.Timestamp(ev.start), ev.days
    else:
        start = pd.Timestamp(ev.start).to_period("M").start_time
        n = (pd.Timestamp(ev.end).to_period("M") - start.to_period("M")).n + 1
    if start not in w.index:
        raise EffectInputError(f"패널에 사건 시작({start.date()})이 없습니다")
    return int(w.index.get_loc(start)), n


def _seg(x: pd.DataFrame | pd.Series, a: int, n: int) -> pd.DataFrame | pd.Series:
    """칸 a부터 n칸. 패널 앞을 벗어나면 빈 조각 (평균이 NaN이 되어 그 단위는 계산에서 빠짐)."""
    return x.iloc[a : a + n] if a >= 0 else x.iloc[0:0]


def _unit_series(w: pd.DataFrame, unit: tuple[str, ...]) -> pd.Series:
    return w[list(unit)].sum(axis=1, min_count=len(unit))


def _index(x: pd.DataFrame | pd.Series, a: int, n: int) -> pd.DataFrame | pd.Series:
    return 100 * x / _seg(x, a, n).mean()


def _neighbors(unit: tuple[str, ...]) -> set[str]:
    adj = refs.adjacency()
    return set(unit).union(*(adj[c] for c in unit))


def _small_sample(panel: pd.DataFrame, base_pos: int, grid: Grid, rules: Rules) -> list[str]:
    """기준 기간에 소표본인 지역. 건수 칼럼이 있으면 건수, 없으면 값으로 봅니다 (값 기준은 정해지면)."""
    ss = rules.small_sample
    has_count = panel["count"].notna().any()
    w = _seg(_wide(panel, "count" if has_count else "value"), base_pos, grid.baseline)
    small = (w.fillna(0) == 0).mean() > ss.zero_share_max
    if has_count:
        mean_min = ss.daily_count_mean_min if grid.period == "D" else ss.monthly_count_mean_min
    else:
        mean_min = ss.value_daily_mean_min if grid.period == "D" else None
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
    slope_alt: float = np.nan  # 사전 추세 검사 전용 비교로 잰 기울기 (rules.verdict.pretrend_basis)


def _unit_effect(
    w: pd.DataFrame,
    unit: tuple[str, ...],
    s: int,
    n: int,
    grid: Grid,
    rules: Rules,
    *,
    candidates: list[str] | None = None,
    comparison: list[str] | None = None,
    pretrend: int | None = None,
    drop: np.ndarray | None = None,
) -> UnitResult | None:
    """한 단위(실제·가짜 사건)의 효과·z·사전 추세 기울기. s·n은 칸 위치와 칸 수.

    비교 지역이 min_regions 미만이거나 z를 못 구하면 None.
    comparison을 주면 그대로 쓰고(시간 경로·강수 재계산),
    아니면 candidates에서 경로가 가까운 top_k를 고릅니다.
    drop은 강수 민감도에서 빼는 칸 (참/거짓 배열, 사건·기준 기간 모두).
    """
    b = s - grid.baseline
    if b < 0:
        return None
    if drop is not None:
        w = w.mask(pd.Series(drop, index=w.index), axis=0)
    u = _index(_unit_series(w, unit), b, grid.baseline)
    if comparison is None:
        cand = [c for c in candidates or [] if c in w.columns]
        idx_c = _index(w[cand], b, grid.baseline)
        # 경로가 가까운 순 (지수 차이의 제곱평균). 상관은 계절 폭이 큰 지역일수록 높게 나와
        # 그런 지역이 비교 지역으로 몰리고 효과가 한쪽으로 치우쳤습니다 (개발 기록 ⑤).
        a = s - grid.corr
        diff = _seg(idx_c, a, grid.corr).sub(_seg(u, a, grid.corr), axis=0)
        rmse = np.sqrt((diff**2).mean()).dropna()
        ranked = sorted(rmse.items(), key=lambda kv: (kv[1], kv[0]))
        comparison = [c for c, _ in ranked[: rules.comparison.top_k]]
    if len(comparison) < rules.comparison.min_regions:
        return None
    ratio = u / _index(w[comparison], b, grid.baseline).mean(axis=1)
    g = 100 * (ratio - 1)
    # 요일 맞추기: 기준 기간의 같은 요일 격차와 비교합니다. 지역마다 주말 효과가 달라
    # 평일만 낀 사건이면 요일 구성만으로 격차가 생기기 때문입니다. 월 단위는 기준 기간 평균 하나.
    key = pd.Series(ratio.index.day_of_week if grid.period == "D" else 0, index=ratio.index)
    level = _seg(ratio, b, grid.baseline).groupby(_seg(key, b, grid.baseline)).mean()
    resid = 100 * (ratio / key.map(level) - 1)
    sd = _seg(resid, b, grid.baseline).std(ddof=1)
    effect = _seg(resid, s, n).mean()
    if not np.isfinite(sd) or sd == 0 or not np.isfinite(effect):
        return None
    blocks = (pretrend or grid.pretrend) // grid.block
    pre = _seg(g, s - blocks * grid.block, blocks * grid.block).to_numpy()
    per_block = None
    if len(pre) == blocks * grid.block:
        with warnings.catch_warnings():  # 통째로 빈 주(강수일 제외 등)는 NaN으로 두고 아래에서 뺌
            warnings.simplefilter("ignore", RuntimeWarning)
            per_block = np.nanmean(pre.reshape(blocks, grid.block), axis=1)
    slope = np.nan
    if per_block is not None and np.isfinite(per_block).sum() >= 3:
        ok = np.isfinite(per_block)
        slope = float(np.polyfit(np.arange(blocks)[ok], per_block[ok], 1)[0])
    return UnitResult(float(effect), float(effect / sd), slope, list(comparison))


def _gap_slope(w: pd.DataFrame, unit: tuple[str, ...], s: int, grid: Grid, cols: list[str]) -> float:
    """cols 평균과 견준 사건 전 주(월) 평균 격차의 기울기."""
    b = s - grid.baseline
    if b < 0 or len(cols) < 3:
        return np.nan
    g = 100 * (
        _index(_unit_series(w, unit), b, grid.baseline) / _index(w[cols], b, grid.baseline).mean(axis=1) - 1
    )
    blocks = grid.pretrend // grid.block
    pre = _seg(g, s - blocks * grid.block, blocks * grid.block).to_numpy()
    if len(pre) != blocks * grid.block:
        return np.nan
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        per_block = np.nanmean(pre.reshape(blocks, grid.block), axis=1)
    ok = np.isfinite(per_block)
    return float(np.polyfit(np.arange(blocks)[ok], per_block[ok], 1)[0]) if ok.sum() >= 3 else np.nan


def _pretrend_slope(
    w: pd.DataFrame, unit: tuple[str, ...], s: int, grid: Grid, cand: list[str], rules: Rules
) -> float:
    """사전 추세 검사 전용 기울기 (효과 추정의 비교 지역과 따로 고름).

    효과용 비교 지역은 사건 전 경로가 대상과 가까운 곳이라, 대상에 추세가 있으면 같은 추세를 따라가는
    지역이 뽑혀 격차에서 추세가 지워집니다. 여기서는 대상·후보 경로에서 각각 직선 추세를 뺀 뒤 가까운
    곳을 골라(계절은 맞추고 추세는 맞추지 않음) 그 평균과의 격차 기울기를 봅니다.
    pool이면 후보 전체 평균과 견줍니다.
    """
    cols = [c for c in cand if c in w.columns and c not in unit]
    if rules.verdict.pretrend_basis == "pool":
        return _gap_slope(w, unit, s, grid, cols)
    b, a = s - grid.baseline, s - grid.corr
    if b < 0 or a < 0 or len(cols) < rules.comparison.min_regions:
        return np.nan
    u = _seg(_index(_unit_series(w, unit), b, grid.baseline), a, grid.corr)
    c = _seg(_index(w[cols], b, grid.baseline), a, grid.corr)
    t = np.arange(len(u), dtype=float)

    def detrend(y: np.ndarray) -> np.ndarray:
        ok = np.isfinite(y)
        if ok.sum() < 3:
            return np.full_like(y, np.nan)
        k, m = np.polyfit(t[ok], y[ok], 1)
        return y - (k * t + m)

    du = detrend(u.to_numpy(dtype=float))
    rmse = {
        col: float(np.sqrt(np.nanmean((detrend(c[col].to_numpy(dtype=float)) - du) ** 2))) for col in cols
    }
    ranked = sorted(((v, k) for k, v in rmse.items() if np.isfinite(v)))
    chosen = [k for _, k in ranked[: rules.comparison.top_k]]
    return _gap_slope(w, unit, s, grid, chosen)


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


def _check_cover(w: pd.DataFrame, s: int, n: int, grid: Grid, targets: tuple[str, ...]) -> None:
    need = max(grid.corr, grid.pretrend, grid.baseline)
    if s - need < 0 or s + n > len(w):
        raise EffectInputError(f"패널이 사건 전 {need}칸과 사건 기간을 덮지 않습니다")
    unknown = [t for t in targets if t not in w.columns]
    if unknown:
        raise EffectInputError(f"패널에 없는 대상 지역: {unknown}")


# ---------------------------------------------------------------- estimate_effect


def estimate_effect(panel: pd.DataFrame, event: Event, rules: Rules, seed: int | None = None) -> EffectCore:
    """소표본 제외 → 경로 확정 → 실제 사건의 효과·z (비교 지역은 한 번만 고르고 바꾸지 않음)."""
    seed = rules.seed if seed is None else seed
    grid = Grid.of(_period_of(panel), rules)
    w = _wide(panel)
    s, n = _locate(w, event, grid)
    _check_cover(w, s, n, grid, event.targets)

    small = _small_sample(panel, s - grid.baseline, grid, rules)
    eligible = [c for c in w.columns if c not in small]
    blocked = _neighbors(event.targets) if rules.comparison.exclude_neighbors else set(event.targets)
    excluded = Excluded(
        neighbors=sorted(blocked - set(event.targets)),
        small_sample=[c for c in small if c not in event.targets],
    )
    pool = [c for c in eligible if c not in blocked]
    k = len(event.targets)
    units = _placebo_units(pool, k, rules, seed)
    # 월 단위에는 시간 대체 검정이 없습니다 (24개월로도 창이 12개를 넘지 못함) → 공간 N 부족은 판단 불가
    enough = len(units) >= rules.placebo.spatial_min_n
    route = ("multi" if k > 1 else "spatial") if enough or grid.period == "M" else "temporal"

    undecidable = []
    if set(event.targets) & set(small):
        undecidable.append("TARGET_SMALL")
    real = _unit_effect(w, event.targets, s, n, grid, rules, candidates=pool)
    if real is None and not undecidable:
        undecidable.append("FEW_COMPARISON")
    if grid.period == "M" and not enough and not undecidable:
        undecidable.append("FEW_PLACEBO")
    return EffectCore(
        event=event, grid=grid, route=route,
        effect_pct=real.effect_pct if real else None, z=real.z if real else None,
        comparison=real.comparison if real else [], excluded=excluded, eligible=eligible,
        placebo_units=units, undecidable=undecidable,
    )  # fmt: skip


def event_path(panel: pd.DataFrame, event: Event, comparison: list[str], rules: Rules) -> pd.DataFrame:
    """실제 사건의 경로 (화면 그림용, 판정에는 쓰지 않음). 기준 기간 시작부터 패널 끝까지.

    _unit_effect와 같은 식입니다. target·compare는 사건 직전 기준 기간 평균을 100으로 놓은 지수
    (compare는 비교 지역마다 지수를 낸 뒤 평균), gap은 요일을 맞춘 격차(%)이고,
    사건 기간 gap의 평균이 effect_pct입니다 (tests/unit/test_effect.py가 지킴).
    """
    grid = Grid.of(_period_of(panel), rules)
    w = _wide(panel)
    s, _ = _locate(w, event, grid)
    b = s - grid.baseline
    cols = [c for c in comparison if c in w.columns]
    if b < 0 or not cols:
        raise EffectInputError("사건 전 기준 기간이나 비교 지역이 없어 경로를 그릴 수 없습니다")
    u = _index(_unit_series(w, event.targets), b, grid.baseline)
    c = _index(w[cols], b, grid.baseline).mean(axis=1)
    ratio = u / c
    key = pd.Series(ratio.index.day_of_week if grid.period == "D" else 0, index=ratio.index)
    level = _seg(ratio, b, grid.baseline).groupby(_seg(key, b, grid.baseline)).mean()
    gap = 100 * (ratio / key.map(level) - 1)
    return pd.DataFrame({"target": u, "compare": c, "gap": gap}).iloc[b:]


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


@dataclass(frozen=True)
class RainOutcome:
    status: str  # done | missing | no_rain_days | all_rain_days
    dry_effect: float | None = None
    removed: int = 0


def _rain_unit(
    w: pd.DataFrame,
    unit: tuple[str, ...],
    s: int,
    n: int,
    comparison: list[str],
    grid: Grid,
    rules: Rules,
    rain: pd.DataFrame | None,
) -> RainOutcome:
    """대상 관측소에서 강수 1mm 이상인 날을 사건·기준 기간에서 빼고 다시 계산."""
    if rain is None or rain.empty:
        return RainOutcome("missing")
    r = rain[rain["stn_id"].isin({refs.emd_to_observatory()[t] for t in unit})]
    r_dates = pd.to_datetime(r["date"])
    span = w.index[s - grid.baseline : s + n]
    if not set(span) <= set(r_dates):
        return RainOutcome("missing")
    wet = w.index.isin(r_dates[r["rain_mm"].to_numpy() >= rules.rain.rain_mm])
    in_event = np.zeros(len(w), bool)
    in_event[s : s + n] = True
    wet_event = int((wet & in_event).sum())
    if wet_event == 0:
        return RainOutcome("no_rain_days")
    if wet_event == n:
        return RainOutcome("all_rain_days", removed=n)
    drop = wet & w.index.isin(span)
    dry = _unit_effect(w, unit, s, n, grid, rules, comparison=comparison, drop=drop)
    if dry is None:
        return RainOutcome("missing")
    return RainOutcome("done", dry.effect_pct, int(drop.sum()))


def _rain_check(outcome: RainOutcome, effect: float, rules: Rules) -> tuple[RainCheck, list[str]]:
    """강수 재계산 결과 → RainCheck와 하향 코드."""
    if outcome.status == "missing":
        return RainCheck(status="missing"), ["RAIN_MISSING"]
    if outcome.status == "no_rain_days":
        return RainCheck(status="no_rain_days"), []
    if outcome.status == "all_rain_days":
        return RainCheck(status="all_rain_days", rain_days_removed=outcome.removed), ["RAIN_ALL_DAYS"]
    dry = outcome.dry_effect
    codes = []
    if np.sign(dry) != np.sign(effect):
        codes.append("RAIN_SIGN_FLIP")
    elif abs(dry) < rules.rain.shrink_ratio * abs(effect):
        codes.append("RAIN_SHRINK")
    check = RainCheck(status="done", effect_pct_no_rain=round(dry, 4), rain_days_removed=outcome.removed)
    return check, codes


def _verdict(
    p: float, rules: Rules, rain_codes: list[str], route: str, pretrend_border: bool = False
) -> tuple[str, list[str]]:
    """p → 단계, 하향(사전 추세 경계·강수, 각각 한 단계), 상한(시간 경로·강수 없음·사건일 전부 비) 순서."""
    v = rules.verdict
    level = "strong" if p <= v.strong_p else "weak" if p <= v.weak_p else "none"
    applied = []
    if pretrend_border and level != "none":
        level = LEVELS[LEVELS.index(level) - 1]
        applied.append("PRETREND_BORDER")
    rain_down = [c for c in rain_codes if c in RAIN_DOWN]
    applied += rain_down
    if rain_down and level != "none":
        level = LEVELS[LEVELS.index(level) - 1]
    caps = {c: rules.rain.missing_cap for c in rain_codes if c in RAIN_CAP}
    if route == "temporal":
        caps["TEMPORAL_CAP"] = v.temporal_cap
    for code, cap in caps.items():
        applied.append(code)
        if cap in LEVELS and LEVELS.index(level) > LEVELS.index(cap):
            level = cap
    return level, applied


def _undecidable(
    base: dict, reasons: list[str], effect: float | None, z: float | None, n: int = 0
) -> EffectResult:
    return EffectResult(
        **base, n_placebo=n, rain=RainCheck(status="missing"), verdict="undecidable",
        undecidable_reasons=reasons, effect_pct=_round(effect), z=_round(z),
    )  # fmt: skip


@dataclass(frozen=True)
class Observed:
    """실제 사건의 판정 입력 (모든 경로 공통)."""

    effect: float
    z: float
    slope: float
    direction: Direction
    route: str
    slope_alt: float = np.nan


def _pretrend_p(obs: Observed, sims: list[UnitResult], basis: str) -> float:
    """사전 추세 순위 p. combined는 두 기울기를 가짜 사건 분포로 표준화해 더한 값의 순위입니다."""
    if basis == "comparison" or not np.isfinite(obs.slope_alt):
        real, sim = obs.slope, np.array([x.slope for x in sims])
    elif basis != "combined":
        real, sim = obs.slope_alt, np.array([x.slope_alt for x in sims])
    else:
        a, b = np.array([x.slope for x in sims]), np.array([x.slope_alt for x in sims])

        def z(v, arr):
            return (v - np.nanmean(arr)) / np.nanstd(arr)

        real, sim = z(obs.slope, a) + z(obs.slope_alt, b), z(a, a) + z(b, b)
    sim = sim[np.isfinite(sim)]
    return _rank_p(real, sim) if np.isfinite(real) and len(sim) else 1.0


def _judge(
    base: dict,
    obs: Observed,
    sims: list[UnitResult],
    rain: tuple[RainCheck, list[str]],
    rules: Rules,
    limitations: list[str],
    labels: list[str] | None = None,
) -> EffectResult:
    """가짜 사건 분포 → p·사전 추세 → 판정표·하향 규칙. labels는 화면 점 그림용 이름 (판정에 안 씀)."""
    z_sim = np.array([x.z for x in sims])
    p = _rank_p(obs.z, z_sim, obs.direction if rules.verdict.tails == "one" else "two")
    pt_p = _pretrend_p(obs, sims, rules.verdict.pretrend_basis)
    pretrend = Pretrend(p=round(pt_p, 4), passed=pt_p > rules.verdict.pretrend_fail_p)
    summary = PlaceboSummary(
        max_abs=round(float(np.abs(z_sim).max()), 4), rank=int((np.abs(z_sim) > abs(obs.z)).sum()) + 1
    )
    common = {
        **base, "effect_pct": _round(obs.effect), "sign": _sign(obs.effect), "z": _round(obs.z),
        "p": round(p, 4), "n_placebo": len(sims), "placebo_z_summary": summary, "pretrend": pretrend,
        "rain": rain[0], "limitations": limitations, "placebo_z": [round(float(x), 4) for x in z_sim],
        "placebo_labels": list(labels or []),
        "placebo_pct": [round(float(x.effect_pct), 4) for x in sims] if labels else [],
    }  # fmt: skip
    if not pretrend.passed:
        return EffectResult(**common, verdict="undecidable", undecidable_reasons=["PRETREND_FAIL"])
    border = pt_p <= rules.verdict.pretrend_warn_p
    verdict, downgrades = _verdict(p, rules, rain[1], obs.route, border)
    if "PRETREND_BORDER" in downgrades:
        common["limitations"] = [
            *limitations,
            "사건 전부터 비교 지역보다 조금 늘거나 줄던 흐름이 있어 판정을 한 단계 낮췄습니다",
        ]
    return EffectResult(**common, verdict=verdict, downgrades=downgrades)


def falsify(
    panel: pd.DataFrame,
    core: EffectCore,
    rules: Rules,
    rain: pd.DataFrame | None = None,
    seed: int | None = None,
) -> EffectResult:
    """가짜 사건 분포로 p·사전 추세를 구하고, 강수 민감도와 판정 규칙을 적용합니다."""
    seed = rules.seed if seed is None else seed
    ev, grid, w = core.event, core.grid, _wide(panel)
    s, n = _locate(w, ev, grid)
    base = {
        "route": core.route,
        "comparison": _comparison_out(w, [(ev.targets, s, core.comparison)], grid),
        "excluded": core.excluded,
        "seed": seed,
    }
    if core.undecidable or core.effect_pct is None:
        return _undecidable(base, core.undecidable or ["FEW_COMPARISON"], core.effect_pct, core.z)

    p_cfg = rules.placebo
    if core.route == "temporal":
        fixed = {"comparison": core.comparison, "pretrend": p_cfg.temporal_pretrend_weeks * 7}
        real = _unit_effect(w, ev.targets, s, n, grid, rules, **fixed)
        starts = [pd.Timestamp(a) for a in _temporal_windows(ev, rules)]
        locs = [int(w.index.get_loc(a)) for a in starts if a in w.index]
        sims = [_unit_effect(w, ev.targets, a, n, grid, rules, **fixed) for a in locs]
        labels = [str(w.index[a].date()) for a in locs]
        min_n = p_cfg.temporal_min_n
    else:
        real = _unit_effect(w, ev.targets, s, n, grid, rules, comparison=core.comparison)
        blocked = _neighbors(ev.targets)
        own_basis = rules.verdict.pretrend_basis != "comparison"
        sims = []
        for unit in core.placebo_units:
            cand = [c for c in core.eligible if c not in blocked and c not in _neighbors(unit)]
            sim = _unit_effect(w, unit, s, n, grid, rules, candidates=cand)
            if sim is not None and own_basis:
                sim = replace(sim, slope_alt=_pretrend_slope(w, unit, s, grid, cand, rules))
            sims.append(sim)
        if real is not None and own_basis:
            pool = [c for c in core.eligible if c not in blocked]
            real = replace(real, slope_alt=_pretrend_slope(w, ev.targets, s, grid, pool, rules))
        labels = ["+".join(unit) for unit in core.placebo_units]
        min_n = p_cfg.spatial_min_n
    labels = [name for x, name in zip(sims, labels, strict=True) if x is not None]
    sims = [x for x in sims if x is not None]
    if real is None or len(sims) < min_n:
        return _undecidable(base, ["FEW_PLACEBO"], core.effect_pct, core.z, len(sims))

    if grid.period == "M":  # 월 합계에서는 며칠의 비가 결과를 좌우하기 어렵다 (idea 4장)
        rain_res = (RainCheck(status="not_applicable"), [])
    else:
        outcome = _rain_unit(w, ev.targets, s, n, core.comparison, grid, rules, rain)
        rain_res = _rain_check(outcome, core.effect_pct, rules)
    obs = Observed(core.effect_pct, core.z, real.slope, ev.direction, core.route, real.slope_alt)
    limits = _limitations(core.route, rain_res[0], core.excluded)
    return _judge(base, obs, sims, rain_res, rules, limits, labels)


# ---------------------------------------------------------------- 시차 시행


def estimate_staggered(
    panel: pd.DataFrame,
    cohorts: list[Event],
    rules: Rules,
    rain: pd.DataFrame | None = None,
    seed: int | None = None,
) -> EffectResult:
    """지역별 시차 시행. 코호트(시작일이 같은 지역 묶음)별 이중차분을 지역 수로 가중평균합니다.

    각 코호트의 비교 지역은 그 사건 창이 끝날 때까지 시행하지 않은 지역에서 고릅니다. 비교 지역이 3곳 미만인
    코호트는 빼고 결과에 적습니다. 가짜 사건은 실제 시작일 묶음을 적격 지역에 무작위로 다시 배정해 만들며,
    유효한 배정이 spatial_min_n 미만이면 판단 불가입니다 (시간 대체 검정은 쓰지 않음).
    """
    seed = rules.seed if seed is None else seed
    cohorts = sorted(cohorts, key=lambda c: (c.start, c.targets))
    grid = Grid.of(_period_of(panel), rules)
    w = _wide(panel)
    pos = [_locate(w, c, grid) for c in cohorts]
    for c, (s, n) in zip(cohorts, pos, strict=True):
        _check_cover(w, s, n, grid, c.targets)
    all_targets = tuple(t for c in cohorts for t in c.targets)
    small = _small_sample(panel, min(s for s, _ in pos) - grid.baseline, grid, rules)
    eligible = [x for x in w.columns if x not in small]
    blocked = _neighbors(all_targets)
    excluded = Excluded(
        neighbors=sorted(blocked - set(all_targets)), small_sample=[x for x in small if x not in all_targets]
    )

    def run(units: list[tuple[str, ...]], extra_block: set[str]) -> list[UnitResult | None]:
        out = []
        for unit, (s, n) in zip(units, pos, strict=True):
            treated = {t for u, (s2, _) in zip(units, pos, strict=True) if s2 <= s + n - 1 for t in u}
            cand = [x for x in eligible if x not in treated | _neighbors(unit) | extra_block]
            out.append(_unit_effect(w, unit, s, n, grid, rules, candidates=cand))
        return out

    real = run([c.targets for c in cohorts], set())
    kept = [i for i, r in enumerate(real) if r is not None]
    sizes = [len(c.targets) for c in cohorts]
    base = {
        "route": "staggered",
        "comparison": _comparison_out(
            w, [(cohorts[i].targets, pos[i][0], real[i].comparison) for i in kept], grid
        ),
        "excluded": excluded,
        "seed": seed,
    }
    if set(all_targets) & set(small):
        return _undecidable(base, ["TARGET_SMALL"], None, None)
    if not kept:
        return _undecidable(base, ["ALL_COHORTS_DROPPED"], None, None)

    def combine(results: list[UnitResult | None]) -> UnitResult | None:
        """남은 코호트(kept)의 가중평균. 가짜 배정에서 그중 하나라도 계산이 안 되면 그 배정은 무효."""
        if any(results[i] is None for i in kept):
            return None
        k = [sizes[i] for i in kept]
        vals = [results[i] for i in kept]
        slopes = [x.slope for x in vals]
        return UnitResult(
            float(np.average([x.effect_pct for x in vals], weights=k)),
            float(np.average([x.z for x in vals], weights=k)),
            float(np.average(slopes, weights=k)) if np.isfinite(slopes).all() else np.nan,
            [],
        )

    combined = combine(real)
    pool = [x for x in eligible if x not in blocked]
    rng = np.random.default_rng(np.random.SeedSequence([seed, 7]))
    sims = []
    if len(pool) >= sum(sizes):
        cuts = np.cumsum([0, *sizes])
        for _ in range(rules.placebo.staggered_draws):
            perm = rng.permutation(pool)
            fake = [tuple(sorted(perm[cuts[i] : cuts[i + 1]])) for i in range(len(sizes))]
            sims.append(combine(run(fake, blocked)))
    sims = [x for x in sims if x is not None]
    if len(sims) < rules.placebo.spatial_min_n:
        return _undecidable(base, ["FEW_PLACEBO"], combined.effect_pct, combined.z, len(sims))

    if grid.period == "M":
        rain_res = (RainCheck(status="not_applicable"), [])
    else:
        outs = [
            _rain_unit(w, cohorts[i].targets, *pos[i], real[i].comparison, grid, rules, rain) for i in kept
        ]
        merged = _combine_rain(outs, [real[i].effect_pct for i in kept], [sizes[i] for i in kept])
        rain_res = _rain_check(merged, combined.effect_pct, rules)
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    limits = _limitations("staggered", rain_res[0], excluded)
    for i, r in enumerate(real):
        if r is None:
            who = ", ".join(names[t] for t in cohorts[i].targets)
            limits.append(f"{cohorts[i].start} 시작 코호트({who})는 비교 지역이 부족해 뺐습니다")
    obs = Observed(combined.effect_pct, combined.z, combined.slope, cohorts[0].direction, "staggered")
    return _judge(base, obs, sims, rain_res, rules, limits)


def _combine_rain(outs: list[RainOutcome], effects: list[float], weights: list[int]) -> RainOutcome:
    """코호트별 강수 재계산을 하나로.

    하나라도 자료가 없으면 missing, 비 온 날이 없는 코호트는 원래 효과를 그대로 씁니다.
    """
    if any(o.status == "missing" for o in outs):
        return RainOutcome("missing")
    if all(o.status == "no_rain_days" for o in outs):
        return RainOutcome("no_rain_days")
    removed = sum(o.removed for o in outs)
    if all(o.status == "all_rain_days" for o in outs):
        return RainOutcome("all_rain_days", removed=removed)
    usable = [
        (o, e, k) for o, e, k in zip(outs, effects, weights, strict=True) if o.status != "all_rain_days"
    ]
    dry = [o.dry_effect if o.status == "done" else e for o, e, _ in usable]
    return RainOutcome("done", float(np.average(dry, weights=[k for *_, k in usable])), removed)


# ---------------------------------------------------------------- 출력 보조


def _comparison_out(
    w: pd.DataFrame, units: list[tuple[tuple[str, ...], int, list[str]]], grid: Grid
) -> list[ComparisonRegion]:
    """비교 지역과 사건 전 상관 (화면 표시용). 시차 시행은 코호트별 비교 지역을 모으되 처음 나온 것만."""
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    out: dict[str, ComparisonRegion] = {}
    for unit, s, codes in units:
        if not codes:
            continue
        b, a = s - grid.baseline, s - grid.corr
        u = _index(_unit_series(w, unit), b, grid.baseline)
        r = _seg(_index(w[codes], b, grid.baseline), a, grid.corr).corrwith(_seg(u, a, grid.corr))
        for c in codes:
            corr = round(float(np.clip(r[c], -1, 1)), 4)
            out.setdefault(c, ComparisonRegion(emd_cd=c, emd_nm=names[c], corr=corr))
    return list(out.values())


def _limitations(route: str, rain: RainCheck, excluded: Excluded) -> list[str]:
    out = []
    if route == "temporal":
        out.append("비교할 수 있는 지역이 적어 같은 지역의 과거 기간과 비교했습니다 (판정 상한: 약함)")
    if rain.status == "missing":
        out.append("강수 자료가 없어 비 온 날 민감도를 확인하지 못했습니다 (판정 상한: 약함)")
    if rain.status == "all_rain_days":
        out.append("사건 기간 내내 비가 와 민감도를 확인할 수 없습니다 (판정 상한: 약함)")
    if excluded.small_sample:
        out.append(f"표본이 작은 지역 {len(excluded.small_sample)}곳은 비교에서 뺐습니다")
    return out


def _round(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(float(x), nd)


def _sign(x: float) -> str:
    return "+" if x > 0 else "-" if x < 0 else "0"
