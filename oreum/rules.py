"""rules.yaml 읽기·검증·해시.

판정과 반출 점검의 기준값은 모두 이 모델을 거쳐 씁니다. 코드에 숫자를 직접 쓰지 않습니다.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from oreum.config import RULES_PATH
from oreum.schema.common import Bundle, Cap


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SmallSample(_Section):
    daily_count_mean_min: float = Field(gt=0)
    monthly_count_mean_min: float = Field(gt=0)
    zero_share_max: float = Field(ge=0, le=1)
    value_daily_mean_min: float | None = None


class Windows(_Section):
    baseline_days: int = Field(gt=0)
    baseline_months: int = Field(gt=0)
    corr_days: int = Field(gt=0)
    corr_months: int = Field(gt=0)
    pretrend_days: int = Field(gt=0)
    pretrend_months: int = Field(gt=0)
    pre_event_months_to_fetch: int = Field(gt=0)
    max_event_days: int = Field(gt=0)
    max_event_months: int = Field(gt=0)


class Comparison(_Section):
    top_k: int = Field(gt=0)
    min_regions: int = Field(gt=0)
    exclude_neighbors: bool

    @model_validator(mode="after")
    def _min_le_top(self) -> Comparison:
        if self.min_regions > self.top_k:
            raise ValueError("comparison.min_regions는 top_k보다 클 수 없습니다")
        return self


class Placebo(_Section):
    spatial_min_n: int = Field(gt=0)
    temporal_min_n: int = Field(gt=0)
    temporal_step_days: int = Field(gt=0)
    temporal_lookback_days: int = Field(gt=0)
    temporal_pretrend_weeks: int = Field(gt=0)
    multi_region_draws: int = Field(gt=0)
    staggered_draws: int = Field(gt=0)


class Verdict(_Section):
    tails: Literal["one", "two"]
    strong_p: float = Field(gt=0, lt=1)
    weak_p: float = Field(gt=0, lt=1)
    pretrend_fail_p: float = Field(gt=0, lt=1)
    # 사전 추세 경계: fail_p < p ≤ warn_p면 판단 불가까지는 아니지만 판정을 한 단계 내림 (완만한 추세 대비)
    pretrend_warn_p: float = Field(default=0.0, ge=0, lt=1)
    # 공간 경로 사전 추세를 무엇과 견줄지: comparison(효과용 비교 지역)
    # / detrended(추세를 뺀 경로로 따로 고른 곳) / pool(비교 후보 전체 평균)
    # / combined(comparison과 detrended를 표준화해 더함)
    pretrend_basis: Literal["comparison", "detrended", "pool", "combined"] = "comparison"
    temporal_cap: Cap

    @model_validator(mode="after")
    def _strong_below_weak(self) -> Verdict:
        if self.strong_p >= self.weak_p:
            raise ValueError("verdict.strong_p는 weak_p보다 작아야 합니다")
        if self.pretrend_warn_p and self.pretrend_warn_p <= self.pretrend_fail_p:
            raise ValueError("verdict.pretrend_warn_p는 pretrend_fail_p보다 커야 합니다")
        return self


class Rain(_Section):
    rain_mm: float = Field(gt=0)
    shrink_ratio: float = Field(gt=0, lt=1)
    missing_cap: Cap


class Anomaly(_Section):
    years: int = Field(gt=0)


class Gate(_Section):
    policy_version: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    min_cell_count: int = Field(gt=0)
    small_cell_label: str
    figure_formats: list[Literal["png", "jpg"]] = Field(min_length=1)
    source_label: str
    r_bundles: list[Bundle]
    default_bundle: Bundle
    min_region_level: Literal["emd"]

    @model_validator(mode="after")
    def _default_in_bundles(self) -> Gate:
        if self.default_bundle not in self.r_bundles:
            raise ValueError("gate.default_bundle이 r_bundles에 없습니다")
        return self


class Plan(_Section):
    max_revisions: int = Field(gt=0)
    max_tool_calls: int = Field(gt=0)
    max_seconds: int = Field(gt=0)
    checklist_files: int = Field(gt=0)
    status_default_months: int = Field(gt=0)
    status_max_months: int = Field(gt=0)


class Llm(_Section):
    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int = Field(gt=0)
    plan_prompt: str
    explain_prompt: str
    send_simple_aggregates: bool


class Rules(_Section):
    version: int = Field(gt=0)
    seed: int = Field(ge=0, lt=2**32)  # 재방문 코드에 32비트로 들어감
    small_sample: SmallSample
    windows: Windows
    comparison: Comparison
    placebo: Placebo
    verdict: Verdict
    rain: Rain
    anomaly: Anomaly
    gate: Gate
    plan: Plan
    llm: Llm

    @property
    def hash(self) -> str:
        """내용 기준 해시 (주석·순서가 바뀌어도 같은 값이면 같은 해시). 앞 12자리."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def load_rules(path: Path = RULES_PATH) -> Rules:
    with path.open(encoding="utf-8") as f:
        return Rules.model_validate(yaml.safe_load(f))


@lru_cache(maxsize=1)
def default_rules() -> Rules:
    return load_rules()
