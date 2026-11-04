"""출력 묶음 ArtifactBundle과 반출 점검 GateReport (스키마 설계 9·10장).

gate는 파일을 다시 읽지 않고 여기 남긴 메타데이터(y_axis, series_kind, numbers)로 판단합니다.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from oreum.schema.common import Bundle, Grade, Model

SeriesKind = Literal["level", "index", "growth"]
NumberKind = Literal["level", "index", "growth", "rank", "pct", "p", "z", "count", "scalar"]
GateRule = Literal[
    "G1_RAW_ROWS",
    "G2_MULTI_PERIOD_LEVEL_TABLE",
    "G3_GROWTH_WITH_LEVEL",
    "G4_SMALL_CELLS",
    "G5_BELOW_EMD",
    "LLM_WHITELIST",
]


class FigureArtifact(Model):
    id: str
    kind: Literal["figure"] = "figure"
    path: str
    y_axis: SeriesKind
    has_value_labels: bool = False
    min_cell_count: int | None = None


class TableArtifact(Model):
    id: str
    kind: Literal["table"] = "table"
    path: str
    columns: list[str]
    series_kind: SeriesKind | None = None
    period_columns: int = Field(default=0, ge=0)
    raw_rows: bool = False
    region_level: Literal["emd", "below_emd", "island"] = "emd"
    min_cell_count: int | None = None


class Number(Model):
    value: float
    kind: NumberKind


class TextArtifact(Model):
    id: str
    kind: Literal["text"] = "text"
    numbers: list[Number] = []


Artifact = Annotated[FigureArtifact | TableArtifact | TextArtifact, Field(discriminator="kind")]


class ArtifactBundle(Model):
    grade: Grade
    bundle: Bundle | None = None  # O등급만이면 None (제한 없음)
    artifacts: list[Artifact] = []


class GateCheck(Model):
    rule: GateRule
    passed: bool
    where: list[str] = []
    fix: str | None = None
    masked: int | None = None


class GateReport(Model):
    stage: Literal["llm", "save"]
    passed: bool
    checks: list[GateCheck]
    auto_fixes: list[str] = []
    label: str
