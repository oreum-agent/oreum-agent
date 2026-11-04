"""실행 흐름 (pipeline) — 가상 데이터로 미리 보기 경로."""

import json
from datetime import date

import pytest

from oreum.pipeline import NotReady, analyze, finish, load_panel, revisit_plan
from oreum.plan.check import plan_check
from oreum.plan.form import draft_from_form
from oreum.report.revisit import decode, encode
from oreum.rules import default_rules

R = default_rules()
TODAY = date(2026, 11, 4)
FULL_HUB = (date(2019, 1, 1), date(2026, 7, 31))
SINGLE = {
    "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
    "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
}  # fmt: skip


def planned(form):
    d = draft_from_form(form, "시험 질문")
    return d, plan_check(d, R, today=TODAY, hub_coverage=FULL_HUB)


def test_가상_미리_보기로_효과_판정과_현황이_나온다():
    a = analyze(*planned(SINGLE), R, synthetic=True)
    assert a.effect is not None and a.effect.verdict in {"strong", "weak", "none", "undecidable"}
    assert a.status is not None and a.event == (date(2024, 11, 28), date(2024, 12, 1))
    assert a.synthetic and a.grade == "O" and a.data_start == date(2023, 11, 1)


def test_시차_시행과_도_전체도_돈다():
    stag = {**SINGLE, "kind": "staggered", "targets": [
        {"emd_nm": "구좌읍", "start": "2024-03-01", "end": "2024-03-31"},
        {"emd_nm": "성산읍", "start": "2024-04-01", "end": "2024-04-30"},
    ]}  # fmt: skip
    a = analyze(*planned(stag), R, synthetic=True)
    assert a.effect is not None and a.effect.route == "staggered"
    island = {**SINGLE, "kind": "islandwide", "targets": [],
              "period_range": {"start": "2024-07-01", "end": "2024-08-31"}}  # fmt: skip
    b = analyze(*planned(island), R, synthetic=True)
    assert b.effect is None and b.anomaly is not None and b.status.rank is None


def test_센터_데이터는_아직_반입이_없어_안내한다():
    status = {
        **SINGLE, "kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
        "targets": [{"emd_nm": "애월읍", "start": "2026-01-01", "end": "2026-06-30"}],
    }  # fmt: skip
    with pytest.raises(NotReady) as e:
        load_panel(*planned(status), R)
    assert e.value.code == "CENTER_INGEST"


def test_동봉본이_기간을_덮지_않으면_안내한다(monkeypatch):
    monkeypatch.setattr("oreum.pipeline.bundle.coverage", lambda: (date(2024, 8, 19), date(2024, 12, 31)))
    with pytest.raises(NotReady) as e:
        load_panel(*planned(SINGLE), R)
    assert e.value.code == "HUB_COVERAGE" and "2023-11-01" in str(e.value)


def test_보고서와_실행_기록을_쓴다(tmp_path):
    a = analyze(*planned(SINGLE), R, synthetic=True)
    result, code = finish(a, R, runs_dir=tmp_path, run_id="r1")
    assert result.gate.passed
    names = {p.name for p in result.files}
    assert {"report.docx", "run.json", "fig_index.png"} <= names
    record = json.loads((tmp_path / "r1" / "run.json").read_text(encoding="utf-8"))
    assert record["rules_hash"] == R.hash and record["effect"]["verdict"] == a.effect.verdict
    assert decode(code).targets == ("50130250",)


def test_R등급_실행_기록에는_수준_계열이_없다(tmp_path):
    a = analyze(*planned(SINGLE), R, synthetic=True)
    a.grade = "R"
    finish(a, R, runs_dir=tmp_path, run_id="r2")
    record = json.loads((tmp_path / "r2" / "run.json").read_text(encoding="utf-8"))
    assert record["status"]["level_series"] == [] and record["status"]["index_series"] == []


@pytest.mark.parametrize("kind", ["single", "status", "islandwide"])
def test_재방문_코드는_계획을_담는다(kind):
    form = dict(SINGLE, kind=kind)
    if kind == "islandwide":
        form.update(targets=[], period_range={"start": "2024-07-01", "end": "2024-08-31"})
    if kind == "status":
        form.update(targets=[{"emd_nm": "노형동", "start": "2025-01-01", "end": "2025-12-31"}])
    d, _ = planned(form)
    rp = revisit_plan(d, R)
    back = decode(encode(rp))
    assert back.kind == kind and back.start == rp.start and back.length == rp.length
