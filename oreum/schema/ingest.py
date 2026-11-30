"""반입 기록 IngestManifest — profile_csv 결과 (스키마 설계 6장).

데이터 값은 담지 않습니다. 행 수·기간·해시만.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from oreum.schema.common import Grade, Model

# SCHEMA_CHANGED: 명세에 없는 칼럼이 있음 (센터 데이터 구조가 갱신되었을 수 있음, 진행은 가능)
# DUP_FILE: 같은 데이터에 내용이 똑같은 파일이 또 있음 (하나만 씀)
# OVERLAP: 같은 달이 든 파일이 둘인데 내용이 다름 (분석 전에 막음). docs/센터_CSV_시험.md C4
IssueCode = Literal[
    "ENCODING_GUESSED", "COLUMN_MISSING", "SCHEMA_CHANGED", "DUP_ROWS", "EMPTY", "DUP_FILE", "OVERLAP"
]


class IngestFile(Model):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    encoding: Literal["utf-8", "utf-8-sig", "cp949"]
    sep: str = ","  # 구분자 (쉼표·탭·세미콜론·세로줄)
    dataset_id: str | None = None
    match: Literal["fingerprint", "user_mapped"] | None = None
    column_map: dict[str, str] = {}  # user_mapped일 때 명세 칼럼 → 파일 칼럼 (칼럼 이름만, 값 없음)
    period_covered: tuple[date, date] | None = None
    rows: int = Field(ge=0)
    grade: Grade | None = None
    issues: list[IssueCode] = []


class MissingItem(Model):
    dataset_id: str
    month: str = Field(pattern=r"^\d{4}-\d{2}$")


class IngestManifest(Model):
    files: list[IngestFile] = []
    missing: list[MissingItem] = []
    unknown_files: list[str] = []
    skipped: dict[str, str] = {}  # 읽어 볼 수조차 없는 파일 이름 → 까닭 (EMPTY_FILE·UNREADABLE·NO_HEADER)
