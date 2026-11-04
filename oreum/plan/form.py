"""폼 입력 → PlanDraft. 폼 모드와 LLM 도구(plan_check·submit_plan)가 같은 변환을 씁니다.

LLM과 폼은 행정동을 이름으로 적고, 코드는 여기서 붙입니다 (모델이 8자리 코드를 외울 필요가 없게).
받을 기간(fetch_range)은 plan_check가 다시 계산하므로, 여기서는 사건·조회 기간 그대로 둡니다.
"""

from __future__ import annotations

from datetime import date

from oreum.data import refs
from oreum.schema.plan import PlanDraft


class FormError(ValueError):
    """폼 값으로 계획을 만들 수 없음 (모르는 행정동 이름, 날짜 형식 등).

    메시지는 화면·LLM에 그대로 보입니다.
    """


def draft_from_form(form: dict, question: str) -> PlanDraft:
    """폼 값 → PlanDraft.

    form: kind, metric_id, dataset_ids, period, targets[{emd_nm, start, end}], period_range(제주 전체),
    direction, commercial, rain_use (rain_source), filters[{column, contains}] (센터 데이터 거르기).
    """
    names = set(refs.emd()["emd_nm"])
    targets = []
    for t in form.get("targets", []):
        if t["emd_nm"] not in names:
            raise FormError(f"모르는 읍면동 이름입니다: {t['emd_nm']} (제주 행정동 43곳 중에서 골라 주세요)")
        targets.append({"emd_cd": refs.emd_code(t["emd_nm"]), **t})
    if targets:
        start = min(date.fromisoformat(t["start"]) for t in targets)
        end = max(date.fromisoformat(t["end"]) for t in targets)
    elif form.get("period_range"):
        start, end = (date.fromisoformat(form["period_range"][k]) for k in ("start", "end"))
    else:
        raise FormError("기간이 없습니다. 대상 지역의 시작일·종료일이나 제주 전체 기간을 적어 주세요")
    rain = form.get("rain_use", False)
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
    }
    try:
        return PlanDraft.model_validate(fields)
    except ValueError as e:
        raise FormError(f"계획 형식이 맞지 않습니다: {e}") from e
