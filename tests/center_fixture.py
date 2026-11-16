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
from oreum.spec import get_spec, load_spec, series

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
    members = [m.id for m in series(ds_id)]
    if members[-1] != ds_id:  # 끝난 판(v01)은 다음 판이 시작하기 전 달까지: 그 판 파일만으로 시험
        nxt = get_spec(members[members.index(ds_id) + 1])
        end = min(end, pd.Period(nxt.available_from, "M") - 1)
    start = end - (months - 1)
    form = {
        "kind": "status", "metric_id": d.metrics[0], "dataset_ids": [d.id], "period": d.period,
        "targets": [{"emd_nm": TARGET, "start": str(start.start_time.date()),
                     "end": str(end.end_time.date())}],
        "period_range": None, "direction": "two", "commercial": False, "rain_use": False,
    }  # fmt: skip
    plan = draft_from_form(form, "시험")
    return plan, plan_check(plan, R, today=TODAY)


def islandwide_plan(ds_id: str, months: int = 1):
    """그 데이터의 마지막 달까지 months달을 보는 제주 전체(이례성) 계획."""
    plan, _ = status_plan(ds_id, months)
    t = plan.targets[0]
    form = {
        "kind": "islandwide", "metric_id": plan.metric_id, "dataset_ids": plan.dataset_ids,
        "period": plan.period, "targets": [], "direction": "two", "commercial": False, "rain_use": False,
        "period_range": {"start": t.start.isoformat(), "end": t.end.isoformat()},
    }  # fmt: skip
    plan = draft_from_form(form, "시험")
    return plan, plan_check(plan, R, today=TODAY)


def write_plan_files(folder: Path, ds_id: str, plan, check, seed: int = 7) -> list[Path]:
    """계획이 받아야 하는 달 중 데이터가 있는 달만 (센터에 없는 달은 만들지 않음).
    판이 나뉜 데이터는 판마다 맡은 달을 그 판 모양으로 씁니다 (expected_months)."""
    paths = []
    for v, ms in expected_months(plan, check).items():
        avail = pd.Period(get_spec(v).available_from, "M").strftime("%Y%m")
        months = [m.replace("-", "") for m in ms]
        paths += write_center(folder, v, [m for m in months if m >= avail], seed)
    return paths
