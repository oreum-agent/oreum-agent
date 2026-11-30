"""현황(StatusResult)과 예년 대비 이례성(AnomalyResult). 효과 판정이 아니므로 p값과 인과 표현이 없습니다.

- 현황: 대상 지역(여러 곳이면 합계)의 수준·지수(조회 기간 평균 = 100) 계열, 전년 같은 달 대비 증감률,
  전년 같은 기간 대비 기간 전체 증감률, 43곳 중 순위 (대상이 한 곳일 때)
- 이례성: 읍면동마다 z = (올해 같은 기간 합계 − 직전 N년 같은 기간 평균) / 직전 N년 표준편차
  (docs/idea.md 4장).
  직전 자료가 N년 미만이면 계산하지 않고 None (화면은 «현황만»)

수준 계열(level_series)과 증감률(yoy)은 함께 내보낼 수 없습니다 (gate G3). 둘 다 계산하고 묶음이 고릅니다.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from oreum.analysis.effect import _period_of, _wide
from oreum.data import refs
from oreum.rules import Rules
from oreum.schema.results import (
    AnomalyResult,
    EmdAnomaly,
    IndexPoint,
    LevelPoint,
    PartialGrowth,
    PctPoint,
    Rank,
    StatusResult,
)

STRONG_Z = 2.0  # 이례성 문구: |z| ≥ 2 «크게», ≥ 1 «다소», 그 밖은 «비슷»
MILD_Z = 1.0


def _range(w: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    return w.loc[pd.Timestamp(start) : pd.Timestamp(end)]


def _expected_len(period: str, start: date, end: date) -> int:
    freq = "D" if period == "D" else "MS"
    a = pd.Timestamp(start) if period == "D" else pd.Timestamp(start).to_period("M").start_time
    return len(pd.date_range(a, pd.Timestamp(end), freq=freq))


def _full_sum(w: pd.DataFrame, start: date, end: date, period: str) -> pd.Series | None:
    """기간의 지역별 합계. 기간을 다 덮지 못하거나 빈칸이 있으면 None."""
    part = _range(w, start, end)
    if len(part) != _expected_len(period, start, end) or part.isna().any().any():
        return None
    return part.sum()


def _year_back(d: date, years: int) -> date:
    return (pd.Timestamp(d) - pd.DateOffset(years=years)).date()


class NoPeriodData(ValueError):
    """보는 기간에 자료가 한 칸도 없음. 분석 쪽(pipeline)이 «진행할 수 없습니다» 안내로 바꿉니다."""


def compute_status(
    panel: pd.DataFrame, targets: list[str], start: date, end: date, partial: bool = False
) -> StatusResult:
    """대상 지역 현황. 패널에 전년 자료가 있으면 증감률도 계산합니다.

    partial이 참이면(현황 분석), 기간 전체의 전년 대비를 못 낼 때 두 해 모두 자료가 다 있는 달끼리만
    비교한 증감률(partial_growth)을 냅니다. 보는 기간 안에 온전히 든 달만 씁니다.
    """
    period = _period_of(panel)
    w = _wide(panel)
    counts = _wide(panel, "count") if panel["count"].notna().any() else None
    unit = w[targets].sum(axis=1, min_count=len(targets))
    cur = _range(unit, start, end).dropna()
    if cur.empty:
        raise NoPeriodData(f"패널에 {start}~{end} 자료가 없습니다")

    mean = cur.mean()
    index_series = [IndexPoint(date=d.date(), index=round(float(100 * v / mean), 4)) for d, v in cur.items()]
    unit_cnt = counts[targets].sum(axis=1, min_count=len(targets)) if counts is not None else None
    level_series = [
        LevelPoint(
            date=d.date(), value=round(float(v), 4),
            count=int(unit_cnt[d]) if unit_cnt is not None and np.isfinite(unit_cnt[d]) else None,
        )
        for d, v in cur.items()
    ]  # fmt: skip

    # 전년 같은 달 대비 (일 단위는 달 합계로, 두 해 모두 그달을 다 덮을 때만)
    monthly = unit.groupby(unit.index.to_period("M")).agg(["sum", "count"])
    days_in = {p: p.days_in_month if period == "D" else 1 for p in monthly.index}
    full = monthly[[monthly.loc[p, "count"] == days_in[p] for p in monthly.index]]["sum"]
    months = pd.period_range(pd.Timestamp(start).to_period("M"), pd.Timestamp(end).to_period("M"), freq="M")
    yoy = [
        PctPoint(date=m.start_time.date(), pct=round(float(100 * (full[m] / full[m - 12] - 1)), 4))
        for m in months
        if m in full.index and (m - 12) in full.index and full[m - 12] > 0
    ]

    this = _full_sum(unit.to_frame(), start, end, period)
    prev = _full_sum(unit.to_frame(), _year_back(start, 1), _year_back(end, 1), period)
    total = None
    if this is not None and prev is not None and float(prev.iloc[0]) > 0:
        total = round(float(100 * (this.iloc[0] / prev.iloc[0] - 1)), 4)

    part = None
    if partial and total is None:
        inside = [m for m in months if m.start_time.date() >= start and m.end_time.date() <= end]
        both = [m for m in inside if m in full.index and (m - 12) in full.index]
        before = float(sum(full[m - 12] for m in both))
        if both and before > 0:
            pct = 100 * (float(sum(full[m] for m in both)) / before - 1)
            part = PartialGrowth(pct=round(pct, 4), months=len(both), of=len(months))

    rank = None
    if len(targets) == 1:
        sums = _range(w, start, end).dropna(axis=1).sum()
        if targets[0] in sums.index:
            order = sorted(sums.items(), key=lambda kv: (-kv[1], kv[0]))
            rank = Rank(value=[c for c, _ in order].index(targets[0]) + 1, of=len(order))
    return StatusResult(
        index_series=index_series, level_series=level_series, yoy=yoy,
        total_growth_pct=total, partial_growth=part, rank=rank, base="조회 기간 평균 = 100",
    )  # fmt: skip


def compute_anomaly(panel: pd.DataFrame, start: date, end: date, rules: Rules) -> AnomalyResult | None:
    """예년 같은 기간 대비 이례성. 직전 rules.anomaly.years년이 다 있어야 계산합니다 (없으면 None)."""
    period = _period_of(panel)
    w = _wide(panel)
    n_years = rules.anomaly.years
    this = _full_sum(w, start, end, period)
    prev = [_full_sum(w, _year_back(start, y), _year_back(end, y), period) for y in range(1, n_years + 1)]
    if this is None or any(p is None for p in prev):
        return None
    past = pd.DataFrame(prev)
    sd = past.std(ddof=1)
    z = ((this - past.mean()) / sd).where(sd > 0).dropna()
    island_past = past.sum(axis=1)
    island_z = float((this.sum() - island_past.mean()) / island_past.std(ddof=1))
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    order = sorted(z.items(), key=lambda kv: (-kv[1], kv[0]))
    by_emd = [EmdAnomaly(emd_nm=names[c], z=round(float(v), 4), rank=i + 1) for i, (c, v) in enumerate(order)]
    years = [start.year - y for y in range(n_years, 0, -1)]
    return AnomalyResult(
        years=years, island_z=round(island_z, 4), by_emd=by_emd, wording=_wording(island_z, years)
    )


def _wording(z: float, years: list[int]) -> str:
    """인과 표현 없이 «예년보다 달랐다/비슷했다»만 씁니다."""
    span = f"{years[0]}~{years[-1]}년" if len(years) > 1 else f"{years[0]}년"
    if abs(z) < MILD_Z:  # «예년보다 비슷했습니다»는 틀린 말이라 조사를 바꿈 (2026-11-13)
        return f"도 전체는 예년({span} 같은 기간)과 비슷했습니다"
    how = ("크게 " if abs(z) >= STRONG_Z else "다소 ") + ("높았습니다" if z > 0 else "낮았습니다")
    return f"도 전체는 예년({span} 같은 기간)보다 {how}"
