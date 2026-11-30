"""여러 스키마가 함께 쓰는 값 종류와 기본 모델 (노션 «스키마 설계»)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

Source = Literal["hub", "center"]
Grade = Literal["O", "R"]
Period = Literal["D", "M"]
RegionLevel = Literal["emd", "bjd", "station", "grid", "observatory", "none"]

Kind = Literal["status", "single", "multi", "staggered", "islandwide"]
Route = Literal["spatial", "temporal", "multi", "staggered"]
Verdict = Literal["strong", "weak", "none", "undecidable"]
Cap = Literal["strong", "weak", "undecidable", "status_only"]
Direction = Literal["two", "up", "down"]
Bundle = Literal["A", "B"]

# 현황 보고서가 무엇에 먼저 답할지 (2026-11-17). AI가 질문을 보고 고르고, 사용자가 계획 확인에서 바꿀 수 있음.
# 보고서의 첫 줄과 순서만 정하고 계산은 초점과 상관없이 모두 함. 맞지 않으면 trend (지금까지의 보고서)
Focus = Literal["trend", "when", "where", "size"]
# 재방문 코드에 대상 행정동이 6비트 × 4칸으로 들어가므로 최대 4곳.
MAX_TARGETS = 4


class Model(BaseModel):
    """모든 스키마의 기본. 정의하지 않은 필드는 받지 않습니다."""

    model_config = ConfigDict(extra="forbid")
