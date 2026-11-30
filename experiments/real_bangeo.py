"""방어축제 2024 실데이터 판정 (허브 내장 데이터). 스칼라만 출력합니다.

사용: uv run python experiments/real_bangeo.py [보고서·그림을 남길 폴더]
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oreum.pipeline import analyze  # noqa: E402
from oreum.plan.check import plan_check  # noqa: E402
from oreum.plan.form import draft_from_form  # noqa: E402
from oreum.rules import load_rules  # noqa: E402

rules = load_rules()
form = {
    "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
    "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
}  # fmt: skip
draft = draft_from_form(form, "2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나")
check = plan_check(draft, rules)
print("fetch", check.fetch_range.start, check.fetch_range.end, [p.code for p in check.problems])
t = time.perf_counter()
a = analyze(draft, check, rules)
print("sec", round(time.perf_counter() - t, 2), "errors", a.errors, "notes", a.notes)
e = a.effect
if e:
    d = e.model_dump(mode="json")
    print(json.dumps(d, ensure_ascii=False, indent=1)[:2500])
if a.status:
    s = a.status.model_dump(mode="json")
    print({k: v for k, v in s.items() if not isinstance(v, list)})

import tempfile  # noqa: E402

from oreum.pipeline import finish  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    tmp = sys.argv[1] if len(sys.argv) > 1 else tmp
    render, run = finish(a, rules, runs_dir=Path(tmp), run_id="real")
    print("gate", render.gate.passed, "files", [p.name for p in render.files])
    print("answer", render.explanation.answer, render.explanation.source)
