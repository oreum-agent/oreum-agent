"""현황에서 더 읽어 내는 값: 규모(합계·평균), 시기(가장 많은 달·적은 달), 요일(평일 대 주말).

새로 데이터를 읽지 않고 현황 결과의 수준 계열(StatusResult.level_series)에서 계산합니다 (2026-11-17).
전에는 현황 보고서의 숫자가 전년 대비와 순위 둘뿐이라 «언제 제일 많이 오나», «하루에 몇 명»에 답하지 못했음.

여기서 낸 값은 기록(run.json)에 따로 남기지 않습니다. 수준 값이라 R등급(센터 데이터)에서는 글·표로 나갈 수
없고(gate G2), 어디에 쓸지는 보고서 쪽(oreum.report.render.fact_texts)이 등급을 보고 정합니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from oreum.schema.results import StatusResult

MIN_MONTHS = 3  # 가장 많은 달·적은 달을 말하려면 다 덮은 달이 이만큼은 있어야 함
MIN_DOW_DAYS = 14  # 평일·주말을 비교하려면 날이 이만큼은 있어야 함 (두 주)
SMALL_RATIO = 1.05  # 가장 많은 달 ÷ 적은 달이 이보다 작으면 «1.0배» 대신 % 차이로 씀
DOW_SAME = 0.02  # 주말 ÷ 평일이 1에서 이만큼 안이면 «비슷»
TIE = 1e-9  # 달 평균이 이 비율 안에서 같으면 같은 값으로 봄 (부동소수 오차로 가짜 «가장 많은 달»이 나옴)


@dataclass(frozen=True)
class MonthFact:
    month: date  # 그달 1일
    total: float
    mean: float  # 일 단위 자료는 하루 평균, 월 단위 자료는 그달 값
    n: int  # 그달에 값이 있는 칸 수


@dataclass(frozen=True)
class StatusFacts:
    period: str  # "D" | "M"
    n: int  # 보는 기간에 값이 있는 칸 수 (날 또는 달)
    gaps: int  # 보는 기간에 값이 없는 칸 수
    total: float
    mean: float  # 칸(하루·한 달) 평균
    months: tuple[MonthFact, ...] = ()  # 다 덮은 달만 (달 중간에서 시작·끝난 달, 빈 날이 있는 달은 뺌)
    months_seen: int = 0  # 값이 하나라도 있는 달 수 (months보다 크면 뺀 달이 있음)
    peak: MonthFact | None = None
    low: MonthFact | None = None
    peak_ratio: float | None = None  # 가장 많은 달 ÷ 가장 적은 달 (평균 기준)
    weekday_mean: float | None = None
    weekend_mean: float | None = None
    weekend_ratio: float | None = None  # 주말 하루 평균 ÷ 평일 하루 평균
    dow: tuple[float, ...] | None = None  # 월~일 하루 평균 (일곱 요일이 다 있을 때)


def _expected(period: str, start: date, end: date) -> int:
    if period == "D":
        return (end - start).days + 1
    # 월 단위 자료의 날짜는 그달 1일: 달 중간에서 시작하면 그달은 보는 기간에 들지 않음
    first = pd.Period(start, "M") + (0 if start.day == 1 else 1)
    return max(0, (pd.Period(end, "M") - first).n + 1)


def status_facts(status: StatusResult | None, period: str, start: date, end: date) -> StatusFacts | None:
    """현황 결과 → 더 읽어 낸 값. 수준 계열이 없으면(옛 기록, R등급 기록) None."""
    if status is None or not status.level_series:
        return None
    s = pd.Series(
        [p.value for p in status.level_series], index=pd.DatetimeIndex([p.date for p in status.level_series])
    )
    total, n = float(s.sum()), len(s)
    by = s.groupby(s.index.to_period("M")).agg(["sum", "count"])
    months = tuple(
        MonthFact(month=m.start_time.date(), total=float(row["sum"]), mean=float(row["sum"] / row["count"]),
                  n=int(row["count"]))
        for m, row in by.iterrows()
        if period != "D" or row["count"] == m.days_in_month
    )  # fmt: skip
    peak = low = ratio = None
    if len(months) >= MIN_MONTHS:
        top = max(months, key=lambda f: (f.mean, -f.month.toordinal()))  # 같으면 앞선 달
        bottom = min(months, key=lambda f: (f.mean, f.month.toordinal()))
        if top.mean - bottom.mean > TIE * max(abs(top.mean), abs(bottom.mean)):  # 값이 같으면 말할 것이 없음
            peak, low = top, bottom
            ratio = top.mean / bottom.mean if bottom.mean > 0 else None
    wd = we = wratio = dow = None
    if period == "D" and n >= MIN_DOW_DAYS:
        weekend = s.index.day_of_week >= 5
        if weekend.any() and (~weekend).any():
            wd, we = float(s[~weekend].mean()), float(s[weekend].mean())
            wratio = we / wd if wd > 0 else None
        each = s.groupby(s.index.day_of_week).mean()
        if len(each) == 7:
            dow = tuple(float(each[i]) for i in range(7))
    return StatusFacts(
        period=period, n=n, gaps=max(0, _expected(period, start, end) - n), total=total, mean=total / n,
        months=months, months_seen=len(by), peak=peak, low=low, peak_ratio=ratio,
        weekday_mean=wd, weekend_mean=we, weekend_ratio=wratio, dow=dow,
    )  # fmt: skip


def dow_word(ratio: float) -> str:
    """주말이 평일보다 많은지: more / less / same."""
    if abs(ratio - 1) < DOW_SAME:
        return "same"
    return "more" if ratio > 1 else "less"


def fmt_level(v: float) -> str:
    """수준 값: 큰 값은 자리 쉼표와 정수로, 작은 값은 소수 한 자리."""
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}"


# 값을 말할 수 있는 지표와 그 단위. 이름으로 짐작하지 않고 명단으로 둡니다: «bus_»로 시작한다고 노선 거리에
# «명»을 붙이거나, 천원 단위 금액에 «원»을 붙이는 일이 없게 (2026-11-17 검토). 명단에 없으면 값을 말하지 않음
# 유동인구(pop_*)의 단위는 빈 글자: 사람 수가 아니라 통신 자료로 추정한 값이라 «명»을 붙이면 틀림
# (내국인 거주인구를 제주 전체로 더하면 제주 인구의 18배쯤, 대정읍 외국인 거주인구가 하루 29,291로 나옴.
# 2026-11-17). 값은 단위 없이 말하고, 사람 수가 아님을 그 자리에서 알림 (messages.FACT_NOT_PEOPLE)
UNITS = {
    "pop_visit": "", "pop_visit_cn": "", "pop_visit_fs": "",
    "pop_resident": "", "pop_resident_fl": "", "pop_worker": "", "bus_users": "명",
    "card_amt": "원", "pos_amt": "원", "amount": "원",
    "card_cnt": "건", "pos_cnt": "건", "cnt": "건",
    "card_user": "명", "pos_user": "명",
}  # fmt: skip
# 평균은 말해도 기간 합계는 뜻이 없는 지표: 날마다 그곳에 있는 사람 수(거주·근무인구)를 날 수만큼 더한 값,
# 달마다 센 이용자 수를 더한 값(같은 사람을 여러 번 셈)
NO_TOTAL = {"pop_resident", "pop_resident_fl", "pop_worker", "card_user", "pos_user"}


def llm_facts(f: StatusFacts | None, unit: str | None, levels: bool, sum_ok: bool = True) -> dict | None:
    """AI(설명 쓰기)에 보낼 값. levels가 거짓이면(센터 데이터) 수준 값·배수를 빼고 달과 많고 적음만.

    보내는 것은 스칼라뿐이고 계열은 없습니다. 달은 «2026-08» 꼴 글자.
    """
    if f is None:
        return None
    out: dict = {"period": f.period}
    if f.peak is not None and f.low is not None:
        out["peak_month"] = f.peak.month.strftime("%Y-%m")
        out["low_month"] = f.low.month.strftime("%Y-%m")
        if levels and f.peak_ratio is not None and f.peak_ratio >= SMALL_RATIO:  # 작은 차이는 «1.0배»가 됨
            out["peak_ratio"] = round(f.peak_ratio, 1)
    if f.weekend_ratio is not None:
        out["weekend"] = dow_word(f.weekend_ratio)
        if levels:
            out["weekend_ratio"] = round(f.weekend_ratio, 2)
    if levels and unit is not None:
        out |= {"mean": round(f.mean, 1), "unit": unit}
        if sum_ok:
            out["total"] = round(f.total, 1)
    return out


def fit_focus(focus: str, kind: str, n_targets: int) -> str:
    """계획에 맞는 초점. 현황이 아니면 초점이 쓰이지 않고, 지역이 한 곳이면 지역 비교를 할 수 없어 trend."""
    if kind != "status" or (focus == "where" and n_targets < 2):
        return "trend"
    return focus


def unit_of(metric_id: str) -> str | None:
    """합계·평균을 말할 수 있는 지표의 단위. 명단에 없는 지표(기온·점포 수·단가 등)는 None.
    유동인구는 빈 글자(값은 말하되 단위를 붙이지 않음)라, 쓰는 쪽은 `is not None`으로 가릅니다."""
    return UNITS.get(metric_id)


def has_total(metric_id: str) -> bool:
    """기간 합계를 말해도 되는 지표인가 (평균만 말하는 지표는 False)."""
    return metric_id in UNITS and metric_id not in NO_TOTAL
