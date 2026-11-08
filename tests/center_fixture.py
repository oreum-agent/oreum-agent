"""센터 CSV 시험 도우미 (docs/센터_CSV_시험.md). 실제 사용자와 같은 길: 가상 CSV 폴더 → profile_csv → 분석."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from oreum.data.ingest import expected_months
from oreum.data.synthetic_center import write_center
from oreum.plan.check import analyzable, plan_check
from oreum.plan.form import draft_from_form
from oreum.rules import load_rules
from oreum.spec import get_spec, load_spec

R = load_rules()
TODAY = date(2026, 11, 8)
TARGET = "애월읍"


def center_ids() -> list[str]:
    """앱에서 고를 수 있는 센터 데이터 (읍면동끼리 견줄 수 있고 지표가 있는 것)."""
    return [d.id for d in load_spec() if d.source == "center" and d.metrics and analyzable(d)]


def status_plan(ds_id: str, months: int = 3):
    """그 데이터의 마지막 달까지 months달 현황 계획 (끝난 데이터는 끝난 달까지)."""
    d = get_spec(ds_id)
    end = pd.Period(d.available_to, "M") if d.available_to else pd.Period("2026-06", "M")
    start = end - (months - 1)
    form = {
        "kind": "status", "metric_id": d.metrics[0], "dataset_ids": [d.id], "period": d.period,
        "targets": [{"emd_nm": TARGET, "start": str(start.start_time.date()),
                     "end": str(end.end_time.date())}],
        "period_range": None, "direction": "two", "commercial": False, "rain_use": False,
    }  # fmt: skip
    plan = draft_from_form(form, "시험")
    return plan, plan_check(plan, R, today=TODAY)


def write_plan_files(folder: Path, ds_id: str, plan, check, seed: int = 7) -> list[Path]:
    """계획이 받아야 하는 달 중 데이터가 있는 달만 (센터에 없는 달은 만들지 않음)."""
    avail = pd.Period(get_spec(ds_id).available_from, "M").strftime("%Y%m")
    months = [m.replace("-", "") for m in expected_months(plan, check)[ds_id]]
    return write_center(folder, ds_id, [m for m in months if m >= avail], seed)
