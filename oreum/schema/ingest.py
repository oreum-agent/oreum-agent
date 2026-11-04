"""반입 기록 IngestManifest — profile_csv 결과 (스키마 설계 6장).

데이터 값은 담지 않습니다. 행 수·기간·해시만.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from oreum.schema.common import Grade, Model

IssueCode = Literal["ENCODING_GUESSED", "COLUMN_MISSING", "DUP_ROWS", "EMPTY"]


class IngestFile(Model):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    encoding: Literal["utf-8", "utf-8-sig", "cp949"]
    dataset_id: str | None = None
    match: Literal["fingerprint", "user_mapped"] | None = None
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
