"""실행 흐름 (pipeline) — 가상 데이터로 미리 보기 경로."""

import json
from datetime import date

import pytest

from oreum.data.synthetic import SynthConfig, make_panel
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
    assert a.compare_index and len(a.compare_index) == len(a.status.index_series)  # 지수 그림의 비교 지역 선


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


def test_내장_데이터가_기간을_덮지_않으면_안내한다(monkeypatch):
    monkeypatch.setattr("oreum.pipeline.bundle.coverage", lambda: (date(2024, 8, 19), date(2024, 12, 31)))
    monkeypatch.setattr(
        "oreum.pipeline.fetch_hub", lambda *a, **k: type("C", (), {"days_missing": [1]})()
    )  # 캐시에 없음
    with pytest.raises(NotReady) as e:
        load_panel(*planned(SINGLE), R)
    # 무엇이 모자라고 어떤 날짜부터면 되는지 (2026-11-05 점검: 예전엔 기간만 늘어놓음)
    assert e.value.code == "HUB_COVERAGE" and "2025-02-17 이후" in str(e.value)
    assert "내장 데이터로만 분석합니다" not in str(e.value)  # 막아 놓고 «분석합니다»라고 하지 않음


def test_앞쪽만_모자라면_있는_기간으로_판정한다(monkeypatch):
    """사건 전 182일(비교 지역·사전 추세)만 있으면 계획의 12개월을 다 채우지 못해도 분석합니다."""
    monkeypatch.setattr("oreum.pipeline.bundle.coverage", lambda: (date(2024, 5, 1), date(2024, 12, 31)))
    monkeypatch.setattr(
        "oreum.pipeline.fetch_hub", lambda *a, **k: type("C", (), {"days_missing": [1]})()
    )  # 캐시에 없음
    loaded = {}

    def load_pop(metric_id, start, end, extra=None):
        loaded["start"] = start
        return make_panel(SynthConfig(start=start, days=(end - start).days + 1), R.seed).panel

    monkeypatch.setattr("oreum.pipeline.bundle.load_pop", load_pop)
    panel, _ = load_panel(*planned(SINGLE), R)
    assert loaded["start"] == date(2024, 5, 1) and "2024-05-01부터" in panel.attrs["hub_note"]
    a = analyze(*planned(SINGLE), R)
    assert a.effect is not None and a.effect.route == "spatial" and a.notes


def test_보고서와_실행_기록을_쓴다(tmp_path):
    a = analyze(*planned(SINGLE), R, synthetic=True)
    result, code = finish(a, R, runs_dir=tmp_path, run_id="r1", timings={"plan": 1.5})
    assert result.gate.passed
    names = {p.name for p in result.files}
    assert {"report.docx", "run.json", "fig_index.png"} <= names
    record = json.loads((tmp_path / "r1" / "run.json").read_text(encoding="utf-8"))
    assert record["rules_hash"] == R.hash and record["effect"]["verdict"] == a.effect.verdict
    # 단계별 걸린 시간 (요구사항 FR-25, 2026-11-06 전엔 칸만 있고 비어 있었음)
    assert {"load", "effect", "status", "explain", "render"} <= set(record["timings"])
    assert all(v >= 0 for v in record["timings"].values())
    assert decode(code).targets == ("50130250",)
    plan = record["plan"]  # 어떤 계획으로 돌렸는지 (2026-11-04 전엔 비어 있었음)
    assert plan["locked"] and plan["kind"] == "single" and plan["targets"][0]["emd_nm"] == "대정읍"
    assert (
        record["downloads"]["total_files"] == 0 and record["downloads"]["auto"][0]["dataset_id"] == "hub:583"
    )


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


@pytest.mark.parametrize(
    ("kind", "targets", "period_range"),
    [
        ("single", [("대정읍", "2024-11-28", "2024-12-01")], None),
        ("staggered", [("구좌읍", "2024-03-01", "2024-03-31"), ("성산읍", "2024-04-01", "2024-05-01")], None),
        ("status", [("노형동", "2025-01-01", "2025-12-31")], None),
        ("islandwide", [], {"start": "2024-07-01", "end": "2024-08-31"}),
    ],
)
def test_재방문_코드로_같은_계획이_돌아온다(kind, targets, period_range):
    from oreum.pipeline import draft_from_revisit

    form = dict(SINGLE, kind=kind, period_range=period_range,
                targets=[{"emd_nm": n, "start": s, "end": e} for n, s, e in targets])  # fmt: skip
    d, check = planned(form)
    back = draft_from_revisit(decode(encode(revisit_plan(d, R))))
    assert back.kind == d.kind and back.dataset_ids == d.dataset_ids and back.metric_id == d.metric_id
    assert [(t.emd_cd, t.start) for t in back.targets] == [(t.emd_cd, t.start) for t in d.targets]
    if kind == "single":
        assert back.targets[0].end == d.targets[0].end and back.rain.use == d.rain.use
    assert plan_check(back, R, today=TODAY, hub_coverage=FULL_HUB).fetch_range == check.fetch_range


def test_가짜_사건_분포는_그림에만_쓴다(tmp_path):
    a = analyze(*planned(SINGLE), R, synthetic=True)
    assert len(a.effect.placebo_z) == a.effect.n_placebo
    assert '"placebo_z":' not in a.effect.model_dump_json()
    result, _ = finish(a, R, runs_dir=tmp_path, run_id="p")
    assert "fig_placebo.png" in {p.name for p in result.files}
    assert '"placebo_z":' not in (tmp_path / "p" / "run.json").read_text(encoding="utf-8")


def test_설정에서_키를_저장한다(tmp_path):
    from oreum.config import read_env, write_env

    env = tmp_path / ".env"
    env.write_text("JEJU_HUB_KEY=hub-test\n", encoding="utf-8")
    write_env("ANTHROPIC_API_KEY", "sk-test-synthetic-value", env)
    assert read_env("ANTHROPIC_API_KEY", env) == "sk-test-synthetic-value"
    assert read_env("JEJU_HUB_KEY", env) == "hub-test"
    write_env("ANTHROPIC_API_KEY", "sk-test-synthetic-new", env)
    assert env.read_text(encoding="utf-8").count("ANTHROPIC_API_KEY") == 1
    with pytest.raises(ValueError):
        write_env("PATH", "x", env)


def test_기록_지우기(tmp_path):
    from oreum.pipeline import clear_runs

    a = analyze(*planned(SINGLE), R, synthetic=True)
    finish(a, R, runs_dir=tmp_path / "runs", run_id="x")
    n = clear_runs(tmp_path / "runs")
    assert n >= 4 and not any((tmp_path / "runs").iterdir())
    assert clear_runs(tmp_path / "없음") == 0


def test_내장_허브_판정에_기상청_강수가_붙는다():
    """방어축제 2024 실데이터: 강수 민감도까지 해서 상한이 풀림 (비 온 날을 빼도 효과가 유지)."""
    d = draft_from_form(SINGLE, "2024.11.28~12.1 대정읍 방어축제 뒤 방문객")
    a = analyze(d, plan_check(d, R), R)
    e = a.effect
    assert e.rain.status == "done" and e.rain.rain_days_removed > 0 and "RAIN_MISSING" not in e.downgrades
    off = draft_from_form({**SINGLE, "rain_use": False}, "같은 질문, 강수 끔")
    b = analyze(off, plan_check(off, R), R)
    assert b.effect.rain.status == "missing" and "RAIN_MISSING" in b.effect.downgrades
    assert (b.effect.effect_pct, b.effect.p) == (e.effect_pct, e.p)  # 강수는 판정 단계만 바꾸고 효과는 같음


def test_지난_결과_목록과_이번_결과_지우기(tmp_path):
    """사이드바 «지난 결과»·결과 화면 «이번 결과 지우기» (2026-11-05 고도화 3·4)."""
    from oreum.pipeline import list_runs, remove_run

    a = analyze(*planned(SINGLE), R, synthetic=True)
    finish(a, R, runs_dir=tmp_path, run_id="20261105-100000-aaaaaa")
    finish(a, R, runs_dir=tmp_path, run_id="20261105-110000-bbbbbb")
    (tmp_path / "깨진").mkdir()
    (tmp_path / "깨진" / "run.json").write_text("{", encoding="utf-8")  # 읽지 못하면 건너뜀
    runs = list_runs(tmp_path)
    assert [r.run_id for r in runs] == ["20261105-110000-bbbbbb", "20261105-100000-aaaaaa"]
    assert runs[0].title.startswith("대정읍 24.11.28~12.01") and runs[0].report is not None
    assert runs[0].plan.targets[0].emd_nm == "대정읍"
    assert remove_run(tmp_path.parent, runs_dir=tmp_path) == 0  # runs 밖은 지우지 않음
    assert remove_run(tmp_path / "20261105-110000-bbbbbb", runs_dir=tmp_path) > 0
    assert [r.run_id for r in list_runs(tmp_path)] == ["20261105-100000-aaaaaa"]


def test_finish는_부를_때의_RUNS_DIR에_쓴다(tmp_path, monkeypatch):
    """화면 시험이 RUNS_DIR을 바꿔도 실제 runs에 쓰던 문제 (2026-11-05)."""
    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path)
    result, _ = finish(analyze(*planned(SINGLE), R, synthetic=True), R, run_id="t")
    assert result.files and all(tmp_path in p.parents for p in result.files)


def _after_bundle(days: int = 4) -> tuple[str, str, date]:
    """내장 데이터 마지막 날 30일 뒤부터 days일, 그리고 그보다 뒤의 «오늘».

    예전엔 «2025년은 내장 밖»을 날짜로 박아 두어, 허브에서 2025~2026년치를 받아 내장하자 깨졌음
    (2026-11-10). 내장 기간이 또 늘어도 늘 «내장 밖»이 되게 그때그때 계산합니다.
    """
    from datetime import timedelta

    from oreum.data import bundle

    start = bundle.coverage()[1] + timedelta(days=30)
    end = start + timedelta(days=days - 1)
    return start.isoformat(), end.isoformat(), end + timedelta(days=90)


def test_인터넷_보충이_꺼지면_내장_기간_밖_계획은_HUB_OFFLINE():
    """계획 확인 화면에서야 막히던 것을 AI 계획 점검에서 미리 (2026-11-07 골든셋 실제 기간 실행)."""

    from oreum.data import bundle
    from oreum.pipeline import offline_check
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from oreum.rules import default_rules

    rules = default_rules()
    start, end, today = _after_bundle(60)
    form = {"kind": "status", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
            "targets": [{"emd_nm": "노형동", "start": start, "end": end}],
            "period_range": None, "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    d = draft_from_form(form, "q")
    c = offline_check(rules)(d, plan_check(d, rules, today=today, hub_coverage=bundle.coverage()))
    assert not c.ok and any(p.code == "HUB_OFFLINE" and p.severity == "error" for p in c.problems)


def test_인터넷_보충이_꺼진_허브_계획은_같은_지표의_센터_CSV를_대안으로_알린다():
    """2025년 방어축제를 «인터넷 보충 켜기»로만 안내하고 센터 유동인구 CSV는 말하지 않았음 (2026-11-09).
    날짜는 내장 기간 밖으로 그때그때 (2025년은 이제 내장됨, 2026-11-10)."""
    from oreum.pipeline import offline_check
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from oreum.rules import load_rules

    rules = load_rules()
    start, end, today = _after_bundle()
    form = {"kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
            "targets": [{"emd_nm": "대정읍", "start": start, "end": end}],
            "period_range": None, "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    d = draft_from_form(form, "q")
    res = offline_check(rules)(d, plan_check(d, rules, today=today))
    p = next(p for p in res.problems if p.code == "HUB_OFFLINE")
    assert "내국인 유동인구(읍면동)" in p.detail and any("center:4-11" in s for s in p.suggest)


def _hub_single(start, end):
    d = draft_from_form({**SINGLE, "targets": [{"emd_nm": "대정읍", "start": start, "end": end}]}, "q")
    return d, plan_check(d, R)


def test_기간_안에_뺀_날이_있으면_날짜와_까닭을_알린다():
    """허브 표에 한 칸이 빠진 날(행 수 687)은 하루를 통째로 빼는데,
    전에는 아무 데도 알리지 않았음 (2026-11-10).
    빼는 규칙은 그대로이고 계획 확인 화면·결과 한계(보고서·실행 기록)에 같은 말로 알립니다."""
    from oreum.pipeline import hub_dropped
    from oreum.report import messages as msg

    d, c = _hub_single("2024-05-13", "2024-05-15")  # 뒤 기간에 2024-05-16(뺀 날)
    notes = hub_dropped(d, c)
    assert len(notes) == 1 and "2024-05-16" in notes[0] and "빈 칸" in notes[0]
    a = analyze(d, c, R)
    assert a.effect is not None and not a.errors
    assert notes[0] in a.notes  # 결과 화면·보고서 한계가 같은 문장
    assert msg.DAYS_BLANK_CELL.split("{")[0] in notes[0]


def test_사건_기간_안의_날이_빠지면_남은_날로_효과를_내고_그_날을_따로_알린다():
    """사건 시작일(2024-05-16)이 뺀 날이어도 엔진은 남은 날로 계산함 (2026-11-10 실측).
    한때 이 경우를 막았는데, 엔진이 멈춘다는 잘못된 판단이었음."""
    from oreum.pipeline import hub_dropped
    from oreum.report import messages as msg

    d, c = _hub_single("2024-05-16", "2024-05-18")
    notes = hub_dropped(d, c)
    assert any(n.startswith(msg.DAYS_IN_EVENT.split("{")[0]) and n.endswith("2024-05-16") for n in notes)
    a = analyze(d, c, R)
    assert a.effect is not None and not a.errors and a.status is not None
    assert set(notes) <= set(a.notes)


def test_뺀_날_목록은_다섯_개까지_보이고_나머지는_수로():
    from oreum.pipeline import _day_list

    days = [date(2024, 1, i) for i in range(1, 9)]
    assert _day_list(days) == "2024-01-01, 2024-01-02, 2024-01-03, 2024-01-04, 2024-01-05 외 3일 (모두 8일)"
    assert _day_list(days[:2]) == "2024-01-01, 2024-01-02"


def test_허브에_없던_날과_빈_칸_날을_나눠_알린다(monkeypatch, tmp_path):
    from oreum.data import bundle, hub
    from oreum.pipeline import dropped_days_text

    monkeypatch.setattr(hub, "HUB_CACHE", tmp_path)
    monkeypatch.setattr(bundle, "rejected_days", lambda: {date(2024, 3, 4)})
    d, _ = _hub_single("2024-05-13", "2024-05-15")
    notes = dropped_days_text(d, [date(2024, 3, 4), date(2024, 3, 5)])
    assert len(notes) == 2
    assert "빈 칸" in notes[0] and "2024-03-04" in notes[0]
    assert "2024-03-05" in notes[1] and "자료가 없는" in notes[1]
