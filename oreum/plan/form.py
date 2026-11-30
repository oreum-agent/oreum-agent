"""폼 입력 → PlanDraft. 폼 모드와 LLM 도구(plan_check·submit_plan)가 같은 변환을 씁니다.

LLM과 폼은 행정동을 이름으로 적고, 코드는 여기서 붙입니다 (모델이 8자리 코드를 외울 필요가 없게).
받을 기간(fetch_range)은 plan_check가 다시 계산하므로, 여기서는 사건·조회 기간 그대로 둡니다.
"""

from __future__ import annotations

from datetime import date

from oreum.analysis.facts import fit_focus
from oreum.data import refs
from oreum.schema.plan import PlanDraft

FOCUSES = ("trend", "when", "where", "size")  # oreum.schema.common.Focus


def rain_default(period: str) -> bool:
    """«비 온 날을 빼고도 결과가 같은지 확인»을 기본으로 켤지: 일 단위 데이터이고 내장 강수 자료가 있을 때.

    폼의 체크 칸 기본값과, AI가 세운 일 단위 효과 계획(oreum.plan.loop)이 같은 함수를 씁니다. 전에는 폼만
    기본으로 켜고 AI 계획은 AI의 답(rain_use)에 맡겨, 11건 중 6건이 꺼진 채 와서 판정 상한이 «약함»으로
    내려갔음 (2026-11-16). 폼에서는 사용자가 체크를 끌 수 있고, 그 선택은 그대로 둡니다.
    """
    from oreum.data import bundle

    return period == "D" and bundle.rain_coverage() is not None


class FormError(ValueError):
    """폼 값으로 계획을 만들 수 없음 (모르는 행정동 이름, 날짜 형식 등).

    메시지는 화면·LLM에 그대로 보입니다.
    """


def _check_kind(kind: str, targets: list[dict]) -> None:
    """분석 종류와 지역 수·시작일이 맞는지 (예전엔 «single은…»처럼 내부 이름이 화면에 나왔음)."""
    n, starts = len(targets), {str(t["start"]) for t in targets}
    if n > 4:
        raise FormError(f"지역은 4곳까지 고를 수 있습니다 (지금 {n}곳)")
    if kind == "single" and n != 1:
        raise FormError(f"한 지역 효과 분석은 지역을 1곳만 골라 주세요 (지금 {n}곳). "
                        "여러 곳이면 «여러 지역…» 분석을 고르세요")  # fmt: skip
    if kind in ("multi", "staggered") and n < 2:
        raise FormError(f"여러 지역 분석은 지역을 2곳 이상 골라 주세요 (지금 {n}곳)")
    if kind == "multi" and len(starts) != 1:
        raise FormError("같은 기간 분석은 지역의 시작일이 모두 같아야 합니다. "
                        "다르면 «시작일이 다른…» 분석을 고르세요")  # fmt: skip
    if kind == "staggered" and len(starts) < 2:
        raise FormError("지역마다 시작일을 다르게 적어 주세요. 모두 같으면 «같은 기간…» 분석을 고르세요")


def draft_from_form(form: dict, question: str) -> PlanDraft:
    """폼 값 → PlanDraft.

    form: kind, metric_id, dataset_ids, period, targets[{emd_nm, start, end}], period_range(제주 전체),
    direction, commercial, rain_use (rain_source), filters[{column, contains}] (센터 데이터 거르기).
    """
    names = set(refs.emd()["emd_nm"])
    if form["kind"] != "islandwide" and not form.get("targets"):
        raise FormError("지역을 한 곳 이상 골라 주세요")
    targets = []
    for t in form.get("targets", []):
        if t["emd_nm"] not in names:
            raise FormError(f"모르는 읍면동 이름입니다: {t['emd_nm']} (제주 행정동 43곳 중에서 골라 주세요)")
        if t["end"] < t["start"]:
            raise FormError(f"{t['emd_nm']}: 종료일({t['end']})이 시작일({t['start']})보다 빠릅니다")
        targets.append({"emd_cd": refs.emd_code(t["emd_nm"]), **t})
    _check_kind(form["kind"], targets)
    if targets:
        start = min(date.fromisoformat(t["start"]) for t in targets)
        end = max(date.fromisoformat(t["end"]) for t in targets)
    elif form.get("period_range"):
        start, end = (date.fromisoformat(form["period_range"][k]) for k in ("start", "end"))
        if end < start:
            raise FormError(f"종료일({end})이 시작일({start})보다 빠릅니다")
    else:
        raise FormError("기간이 없습니다. 대상 지역의 시작일·종료일이나 제주 전체 기간을 적어 주세요")
    rain = form.get("rain_use", False)
    focus = form.get("focus") or "trend"
    fields = {
        "question": question,
        "kind": form["kind"],
        "metric_id": form["metric_id"],
        "dataset_ids": form["dataset_ids"],
        "targets": targets,
        "period": form["period"],
        "fetch_range": {"start": start.isoformat(), "end": end.isoformat()},
        "direction": form.get("direction", "two"),
        "commercial": form.get("commercial", False),
        "rain": {"use": rain, "source": form.get("rain_source", "kma_asos") if rain else "none"},
        "filters": form.get("filters") or [],
        # 모르는 값·맞지 않는 값은 추세로 (보고서는 어떤 경우에도 나옴)
        "focus": fit_focus(focus if focus in FOCUSES else "trend", form["kind"], len(targets)),
    }
    try:
        return PlanDraft.model_validate(fields)
    except ValueError as e:  # pydantic 영어 설명 대신 우리 검사 문구만 (2026-11-05 점검)
        errors = getattr(e, "errors", lambda: [])()
        why = errors[0]["msg"].removeprefix("Value error, ") if errors else "날짜와 지역을 다시 확인해 주세요"
        raise FormError(f"계획을 만들 수 없습니다: {why}") from e
