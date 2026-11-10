"""실행 기록 RunRecord — runs/<run_id>/run.json (스키마 설계 11장).

패널(데이터)은 담지 않고, 프롬프트·응답 본문도 저장하지 않습니다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from oreum.schema.artifacts import ArtifactBundle, GateReport
from oreum.schema.common import Model
from oreum.schema.ingest import IngestManifest
from oreum.schema.plan import AnalysisPlan, DownloadTable
from oreum.schema.results import AnomalyResult, EffectResult, StatusResult


class LlmCall(Model):
    stage: Literal["plan", "explain"]
    model: str
    prompt_version: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    tool_calls: int = Field(default=0, ge=0)
    gate_passed: bool | None = None


class RunRecord(Model):
    run_id: str
    created_at: datetime
    app_version: str
    rules_version: int
    rules_hash: str
    spec_dict_hash: str | None = None
    # «만든 보고서 다시 보기»에서 코드를 다시 보여 주려고 (계획만 담김, 데이터 값 없음)
    revisit_code: str | None = None
    plan: AnalysisPlan | None = None
    downloads: DownloadTable | None = None
    ingest: IngestManifest | None = None
    effect: EffectResult | None = None
    status: StatusResult | None = None
    anomaly: AnomalyResult | None = None
    bundle: ArtifactBundle | None = None
    gate: GateReport | None = None
    llm_calls: list[LlmCall] = []
    timings: dict[str, float] = {}
    errors: list[str] = []
