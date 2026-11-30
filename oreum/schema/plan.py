"""분석 계획 AnalysisPlan과 조회표 DownloadTable (스키마 설계 4·5장)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from oreum.schema.common import MAX_TARGETS, Cap, Direction, Focus, Kind, Model, Period, Route


class DateRange(Model):
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> DateRange:
        if self.end < self.start:
            raise ValueError("종료일이 시작일보다 빠릅니다")
        return self


class Target(DateRange):
    """사건 대상 읍면동 하나. status에서는 start/end가 조회 기간."""

    emd_cd: str = Field(pattern=r"^\d{8}$")
    emd_nm: str


class RainOption(Model):
    use: bool
    source: Literal["kma_asos", "center_5_02", "none"] = "none"


class DimFilter(Model):
    """센터 데이터의 범주 칸(업종 등)으로 거르기. 사용자가 적은 검색어가 든 행만 셉니다.

    검색어는 사용자가 입력한 것이라 파일 내용(행 값)을 화면에 보여 줄 필요가 없습니다.
    """

    column: str  # 명세의 dim 칼럼 영문 이름 (예: biz_mid_nm)
    contains: str = Field(min_length=1, max_length=40)


class Expected(Model):
    """plan_check가 미리 알려 주는 예상. 데이터를 받은 뒤 estimate_effect가 확정합니다."""

    route: Route | None = None
    cap: Cap
    reasons: list[str] = []


class Revision(Model):
    n: int = Field(ge=1)
    problem: str
    change: str


class PlanDraft(Model):
    """LLM·폼이 만드는 계획 초안. plan_check와 submit_plan의 입력."""

    question: str
    kind: Kind
    metric_id: str
    dataset_ids: list[str] = Field(min_length=1)
    targets: list[Target] = Field(max_length=MAX_TARGETS)
    period: Period
    fetch_range: DateRange
    direction: Direction = "two"
    purpose: Literal["report", "status"] = "report"
    commercial: bool = False
    rain: RainOption = RainOption(use=False)
    filters: list[DimFilter] = Field(default=[], max_length=3)  # 센터 데이터만. 재방문 코드에는 담지 않음
    # 현황 보고서의 초점 (첫 줄과 순서). 현황이 아니면 쓰이지 않음. 재방문 코드에는 담지 않음
    focus: Focus = "trend"

    @model_validator(mode="after")
    def _targets_match_kind(self) -> PlanDraft:
        n = len(self.targets)
        starts = {t.start for t in self.targets}
        if self.kind == "single" and n != 1:
            raise ValueError("single은 대상 지역이 1곳이어야 합니다")
        if self.kind == "multi" and (n < 2 or len(starts) != 1):
            raise ValueError("multi는 대상 2곳 이상, 시작일이 모두 같아야 합니다")
        if self.kind == "staggered" and (n < 2 or len(starts) < 2):
            raise ValueError("staggered는 대상 2곳 이상, 시작일이 서로 달라야 합니다")
        if self.kind == "status" and n < 1:
            raise ValueError("status는 조회할 지역이 1곳 이상 필요합니다")
        if self.kind == "islandwide" and n > 1:
            raise ValueError("islandwide는 기간 하나만 담습니다 (targets 0~1개)")
        return self


class AnalysisPlan(PlanDraft):
    """사용자가 확인하면 잠기는 계획. 잠긴 뒤에는 바꾸지 않습니다."""

    plan_id: str
    expected: Expected
    revisions: list[Revision] = []
    locked: bool = False
    rules_version: int


ProblemCode = Literal[
    "UNKNOWN_DATASET", "UNKNOWN_EMD", "DATE_AMBIGUOUS", "DATE_OUT_OF_RANGE", "EVENT_TOO_LONG",
    "PER_EMD_ONLY", "NO_COUNT_PAIR", "ISLANDWIDE", "ANOMALY_SHORT", "TOO_MANY_FILES", "RAIN_MISSING",
    "HUB_QUOTA", "COMMERCIAL_R", "FILTER_COLUMN", "FILTER_REGION", "NOT_REGIONAL", "HUB_OFFLINE",
    "VERSION_JOIN",  # 판(_v01·_v02)을 이어 붙임
    "MONTHLY_ROUNDED", "MONTHLY_SHORT_EVENT",  # 달 단위 데이터에 묻히는 짧은 행사 (2026-11-09)
    # 사용자가 말한 것과 어긋남 (plan.notes.said_problems)
    "SAID_DATE", "SAID_REGION", "SAID_DAYS", "SAID_EVENT",
    "FILTER_WORD",  # 업종 표에 없는 거르기 말 (2026-11-16)
    "DATA_HOLE",  # 허브가 통째로 내주지 않는 구간에 걸림 (중국인 방문인구 2025-04~05, 2026-11-16)
    "STEADY_METRIC",  # 거주인구처럼 날마다 거의 변하지 않는 지표로 효과를 판정함 (2026-11-17)
]  # fmt: skip


class Problem(Model):
    """plan_check가 찾은 문제 하나. error가 하나라도 있으면 ok=false (warn은 알리기만)."""

    code: ProblemCode
    severity: Literal["error", "warn"]
    field: str
    detail: str
    suggest: list[str] = []


class FileCount(Model):
    auto: int = Field(ge=0)
    manual: int = Field(ge=0)


class PlanCheck(Model):
    """plan_check 결과 (도구(API) 설계 2.2). LLM에는 이 객체를 그대로 돌려줍니다."""

    ok: bool
    problems: list[Problem] = []
    files: FileCount
    fetch_range: DateRange
    expected: Expected
    hub_calls_needed: int = Field(ge=0)
    # 받을 기간 가운데 실제로 쓰는 구간들 (비어 있으면 fetch_range 전체). 제주 전체 이례성은 보는 기간과
    # 예년 같은 기간만 쓰므로, 그 사이 날은 허브에서 받지 않음 (2026-11-13). 기록·LLM으로는 나가지 않음
    fetch_windows: list[DateRange] = Field(default=[], exclude=True)

    def wanted(self, day: date) -> bool:
        """그날 자료가 분석에 필요한가."""
        return not self.fetch_windows or any(w.start <= day <= w.end for w in self.fetch_windows)

    def months(self) -> list[str]:
        """받아야 하는 달 (YYYY-MM). 센터 CSV 조회표·받기 확인·읽기가 모두 이 목록을 씁니다."""
        return months_of(self.fetch_range, self.fetch_windows)


def months_of(rng: DateRange, windows: list[DateRange]) -> list[str]:
    """받을 기간의 달 목록 (YYYY-MM). 쓰는 구간(windows)이 있으면 그 구간에 걸친 달만."""
    out: list[str] = []
    for w in windows or [rng]:
        first, last = (date(d.year, d.month, 1) for d in (w.start, w.end))
        while first <= last:
            if (ym := f"{first:%Y-%m}") not in out:
                out.append(ym)
            first = date(first.year + first.month // 12, first.month % 12 + 1, 1)
    return out


class AutoItem(Model):
    dataset_id: str
    range: DateRange
    status: Literal["bundled", "fetched", "partial", "unavailable"]


class ManualItem(Model):
    seq: int = Field(ge=1)
    dataset_id: str
    name_ko: str
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    conditions: dict[str, str] = {}
    received: bool = False


class DownloadTable(Model):
    """total_files는 실제 파일 수. 범위 다운로드가 되는 데이터는 manual 한 줄이 여러 파일일 수 있습니다."""

    total_files: int = Field(ge=0)
    auto: list[AutoItem] = []
    manual: list[ManualItem] = []
    checklist_mode: bool = False
