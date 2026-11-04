"""출력 묶음 ArtifactBundle과 반출 점검 GateReport (스키마 설계 9·10장).

gate는 파일을 다시 읽지 않고 여기 남긴 메타데이터(y_axis, series_kind, numbers)로 판단합니다.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from oreum.schema.common import Bundle, Grade, Model

SeriesKind = Literal["level", "index", "growth", "stat"]  # stat: 가짜 사건 z 분포 같은 검정 통계 (응용집계)
NumberKind = Literal["level", "index", "growth", "rank", "pct", "p", "z", "count", "scalar"]
# 반출 기준(제주빅데이터센터 데이터 반출 정책, 2026.09.01 개정)과의 대응은 노션 «도구(API) 설계» 2.7.
GateRule = Literal[
    "G1_RAW_ROWS",  # 원본·발췌 불가
    "G2_LEVEL_AS_TEXT",  # 단순집계(수준값)는 텍스트·표·CSV 불가, 그림 안에서만
    "G3_GROWTH_WITH_LEVEL",  # 증감률 계열과 수준값을 한 묶음에 두면 역변환 가능
    "G4_SMALL_CELLS",  # 10 미만 단순집계는 범주·삭제·비식별 처리
    "G5_BELOW_EMD",  # 읍면동보다 작은 단위 불가 (정책은 블록 초과, 오름은 더 엄격)
    "G6_FIGURE_FORMAT_SOURCE",  # 그림은 png·jpg만, 출처 표기 필수
    "LLM_WHITELIST",
]


class FigureArtifact(Model):
    id: str
    kind: Literal["figure"] = "figure"
    path: str
    format: Literal["png", "jpg", "svg", "html"] = "png"
    y_axis: SeriesKind
    has_value_labels: bool = False
    min_cell_count: int | None = None
    source_label: str | None = None  # 예: "제주빅데이터센터, 카드 이용 현황(읍면동)_v02(2025.05~2026.04)"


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
