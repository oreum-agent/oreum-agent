"""결과 객체: EffectResult · StatusResult · AnomalyResult (스키마 설계 8장).

판정에 쓴 숫자는 모두 사건·지역 단위 스칼라입니다. 가짜 사건 분포는 그림에만 쓰고 표로 내지 않습니다.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from oreum.schema.common import Model, Route, Verdict

Downgrade = Literal[
    "TEMPORAL_CAP", "RAIN_MISSING", "RAIN_SIGN_FLIP", "RAIN_SHRINK", "RAIN_ALL_DAYS", "PRETREND_BORDER"
]
UndecidableReason = Literal[
    "PRETREND_FAIL", "TARGET_SMALL", "FEW_COMPARISON", "FEW_PLACEBO", "ALL_COHORTS_DROPPED"
]


class ComparisonRegion(Model):
    emd_cd: str
    emd_nm: str
    corr: float = Field(ge=-1, le=1)


class Excluded(Model):
    neighbors: list[str] = []
    small_sample: list[str] = []


class PlaceboSummary(Model):
    max_abs: float = Field(ge=0)
    rank: int = Field(ge=1)


class Pretrend(Model):
    """JSON에서는 설계 문서대로 "pass" 키를 씁니다 (파이썬 예약어라 필드명은 passed)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    p: float = Field(ge=0, le=1)
    passed: bool = Field(alias="pass")


class RainCheck(Model):
    status: Literal["done", "missing", "not_applicable", "no_rain_days", "all_rain_days"]
    effect_pct_no_rain: float | None = None
    rain_days_removed: int = Field(default=0, ge=0)


class EffectResult(Model):
    route: Route
    effect_pct: float | None = None
    sign: Literal["+", "-", "0"] | None = None
    z: float | None = None
    p: float | None = Field(default=None, ge=0, le=1)
    n_placebo: int = Field(ge=0)
    placebo_z_summary: PlaceboSummary | None = None
    comparison: list[ComparisonRegion] = []
    excluded: Excluded = Excluded()
    pretrend: Pretrend | None = None
    rain: RainCheck
    verdict: Verdict
    downgrades: list[Downgrade] = []
    undecidable_reasons: list[UndecidableReason] = []
    route_changed_from_plan: bool = False
    limitations: list[str] = []
    seed: int = Field(ge=0, lt=2**32)
    # 가짜 사건 z 분포. 그림(가짜 사건 분포)에만 쓰고 JSON·실행 기록·LLM으로는 내보내지 않습니다 (8.1).
    placebo_z: list[float] = Field(default=[], exclude=True)
    # 가짜 사건마다 무엇인지(지역 코드를 «+»로 이은 것, 시간 경로는 시작일)와 효과 %. placebo_z와 같은 순서.
    # 화면의 점 그림에서 마우스를 올렸을 때만 씀 (기록·LLM으로 나가지 않음). 시차 시행은 비어 있음
    placebo_labels: list[str] = Field(default=[], exclude=True)
    placebo_pct: list[float] = Field(default=[], exclude=True)

    @model_validator(mode="after")
    def _consistent(self) -> EffectResult:
        if self.verdict == "undecidable":
            if not self.undecidable_reasons:
                raise ValueError("판단 불가에는 사유 코드가 있어야 합니다")
        elif self.p is None or self.effect_pct is None:
            raise ValueError("판정이 있으면 p와 effect_pct가 있어야 합니다")
        return self


class IndexPoint(Model):
    date: date
    index: float


class LevelPoint(Model):
    date: date
    value: float
    count: int | None = None


class PctPoint(Model):
    date: date
    pct: float


class Rank(Model):
    value: int = Field(ge=1)
    of: int = Field(ge=1)


class PartialGrowth(Model):
    """기간 전체의 전년 대비를 못 낼 때, 두 해 모두 자료가 다 있는 달끼리만 비교한 증감률 (2026-11-17).

    허브 외국인 유동인구는 2025-04~05가 비어, 그 두 달이 낀 기간(보는 기간이든 전년 같은 기간이든)은
    전년 대비가 통째로 없었음. «늘었나»에 답이 없어, 남은 달끼리 비교한 값을 따로 냅니다.
    """

    pct: float
    months: int  # 비교한 달 수
    of: int  # 보는 기간에 걸친 달 수


class StatusResult(Model):
    """level_series와 yoy는 같은 묶음에 나갈 수 없습니다 (gate G3). 둘 다 계산하고 묶음이 고릅니다."""

    index_series: list[IndexPoint] = []
    level_series: list[LevelPoint] = []
    yoy: list[PctPoint] = []
    total_growth_pct: float | None = None
    partial_growth: PartialGrowth | None = None  # total_growth_pct가 없을 때만 (현황에서만 계산)
    rank: Rank | None = None
    base: str


class RegionStatus(Model):
    """지역이 여럿인 현황에서 한 지역의 결과 (지역 하나로 낸 StatusResult 그대로).

    StatusResult는 대상 지역을 더한 값이고, 이것은 지역마다 따로 낸 값입니다 (2026-11-16).
    """

    emd_cd: str
    emd_nm: str
    status: StatusResult
    no_yoy_gap: bool = False  # 전년 대비를 못 낸 까닭이 이 지역의 빈 날
    # 보는 기간이 짧을 때 추이 그림에 쓰는 앞 자료까지의 지수. 그림에만 쓰고 기록·LLM으로 내보내지 않습니다
    wide_index: list[IndexPoint] = Field(default=[], exclude=True)


class EmdAnomaly(Model):
    emd_nm: str
    z: float
    rank: int = Field(ge=1)


class AnomalyResult(Model):
    """직전 자료가 years년 미만이면 만들지 않고 현황만 냅니다. p값 없음."""

    years: list[int] = Field(min_length=1)
    island_z: float
    by_emd: list[EmdAnomaly] = []
    wording: str
    causal_blocked: bool = True
