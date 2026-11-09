"""데이터 명세 사전 spec_dict.json의 항목 (스키마 설계 3장)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from oreum.schema.common import Grade, Model, Period, RegionLevel, Source

# region_attr: 지역을 나타내는 칸이지만 분석 단위는 아님 (시군구·도심구분·행정동명 등).
# 이 칸으로 좁히면 비교 지역이 빠지므로 좁히기에 쓰지 않습니다.
# (2026-11-09: «시군구»가 좁히기 기본 칸으로 잡혔음)
ColumnRole = Literal["date", "region", "region_attr", "count", "amount", "value", "dim", "ignore"]


class SpecColumn(Model):
    en: str
    ko: str
    type: str
    role: ColumnRole
    format: str | None = None
    count_pair: str | None = None

    @model_validator(mode="after")
    def _amount_needs_count(self) -> SpecColumn:
        # 금액은 원 단위라 '10 미만' 점검을 건수로 해야 합니다 (idea 4장).
        if self.role == "amount" and not self.count_pair:
            raise ValueError(f"금액 칼럼 {self.en}에 count_pair(짝이 되는 건수 칼럼)가 없습니다")
        return self


class SpecDataset(Model):
    id: str = Field(pattern=r"^(hub|center):[\w-]+$")
    name_ko: str
    source: Source
    grade: Grade
    provider: str | None = None
    period: Period
    available_from: str | None = None
    available_to: str | None = None  # 끝난 데이터의 마지막 달 (YYYY-MM). None이면 계속 갱신
    region_level: RegionLevel
    whole_region_one_file: bool | None = None
    keywords: list[str] = []
    description: str = ""
    columns: list[SpecColumn]
    metrics: list[str] = []
    fingerprint: list[str]

    @model_validator(mode="after")
    def _check_refs(self) -> SpecDataset:
        names = {c.en for c in self.columns}
        missing = [f for f in self.fingerprint if f not in names]
        if missing:
            raise ValueError(f"{self.id}: fingerprint 칼럼이 columns에 없습니다: {missing}")
        for c in self.columns:
            if c.count_pair and c.count_pair not in names:
                raise ValueError(f"{self.id}: {c.en}의 count_pair {c.count_pair}가 columns에 없습니다")
        if not self.id.startswith(self.source + ":"):
            raise ValueError(f"{self.id}: id 접두어와 source({self.source})가 다릅니다")
        return self


class SpecHit(Model):
    """search_spec 결과 한 줄. LLM에 그대로 보여 주는 요약이라 칼럼 전체는 넣지 않습니다."""

    id: str
    name_ko: str
    score: float
    matched: list[str]
    source: Source
    grade: Grade
    period: Period
    region_level: RegionLevel
    available_from: str | None = None
    available_to: str | None = None
    metrics: list[str] = []
    dims: list[str] = []  # 거를 수 있는 범주 칸 «영문=한국어» (센터 데이터만, 예: biz_mid_nm=중분류업종명)
