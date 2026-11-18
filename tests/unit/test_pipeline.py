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
    assert not a.synthetic_csv  # 가상 미리 보기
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


def test_키_지우기는_키만_지우고_다른_줄은_남긴다(tmp_path):
    from oreum.config import read_env, remove_keys, saved_keys, write_env

    env = tmp_path / ".env"
    assert saved_keys(env) == [] and remove_keys(env) == 0  # 파일이 없어도 됨
    assert not env.exists()
    env.write_text("# 메모\nOTHER=1\n", encoding="utf-8")
    write_env("ANTHROPIC_API_KEY", "abcd-test", env)
    write_env("JEJU_HUB_KEY", "efgh-test", env)
    write_env("JEJU_HUB_QUOTA_POP", "20000", env)
    assert saved_keys(env) == ["ANTHROPIC_API_KEY", "JEJU_HUB_KEY"]
    assert remove_keys(env) == 2
    assert saved_keys(env) == [] and read_env("ANTHROPIC_API_KEY", env) is None
    assert env.read_text(encoding="utf-8") == "# 메모\nOTHER=1\nJEJU_HUB_QUOTA_POP=20000\n"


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
    """사이드바 «만든 보고서»·결과 화면 «이번 결과 지우기» (2026-11-05 고도화 3·4)."""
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


def _hub_single(start, end, emd="대정읍"):
    d = draft_from_form({**SINGLE, "targets": [{"emd_nm": emd, "start": start, "end": end}]}, "q")
    return d, plan_check(d, R)


def test_한_지역의_칸이_빠진_날은_그_지역만_빼서_다른_지역_판정이_바뀌지_않는다():
    """전에는 추자면 «10세 미만» 한 칸 때문에 그날 43곳을 다 버려, 2025 방어축제 대정읍이 «강함»에서
    «약함»(사전 추세 경계)으로 떨어졌음 (2026-11-10 A·B·C 비교). 이제 추자면만 그날 뺌."""
    from oreum.pipeline import hub_dropped
    from oreum.report import messages as msg

    d, c = _hub_single("2025-11-20", "2025-11-23")
    assert hub_dropped(d, c) == []  # 대정읍엔 빈 날이 없음 → 알릴 것 없음
    a = analyze(d, c, R)
    assert a.effect.verdict == "strong" and "PRETREND_BORDER" not in a.effect.downgrades
    assert not any(msg.DAYS_BLANK_CELL.split("(")[0] in n for n in a.notes)
    assert any(n.startswith("순위는 빈 날이 없는") for n in a.notes) == (a.status.rank.of < 43)


def test_대상_지역의_빈_날과_사건_기간의_빈_날을_알리고_남은_날로_효과를_낸다():
    """2025-03-09는 추자면의 «남 10세미만» 칸이 빠진 날. 효과 엔진은 남은 날로 계산함 (실측)."""
    from oreum.pipeline import hub_dropped
    from oreum.report import messages as msg

    d, c = _hub_single("2025-03-08", "2025-03-10", emd="추자면")
    notes = hub_dropped(d, c)
    assert notes[0].startswith("추자면: ") and "이 지역만" in notes[0]
    assert notes[1].startswith(msg.DAYS_IN_EVENT.split("{")[0]) and notes[1].endswith("2025-03-09")
    a = analyze(d, c, R)
    assert a.effect is not None and not a.errors
    assert set(notes) <= set(a.notes)  # 계획 확인 화면과 결과·보고서 한계가 같은 문장
    # 전년 대비를 못 낸 까닭은 «전년이 없어»가 아니라 빈 날 (전에는 잘못 알렸음)
    assert a.status.total_growth_pct is None and a.no_yoy_gap == ["추자면"]


def test_뺀_날_목록은_다섯_개까지_보이고_나머지는_수로():
    from oreum.pipeline import _day_list

    days = [date(2024, 1, i) for i in range(1, 9)]
    assert _day_list(days) == "2024-01-01, 2024-01-02, 2024-01-03, 2024-01-04, 2024-01-05 외 3일 (모두 8일)"
    assert _day_list(days[:2]) == "2024-01-01, 2024-01-02"


def test_하루_통째로_빠진_날은_표가_이상한_날과_허브에_없던_날을_나눠_알린다(monkeypatch, tmp_path):
    from oreum.data import bundle, hub
    from oreum.pipeline import Gaps, gap_notes

    monkeypatch.setattr(hub, "HUB_CACHE", tmp_path)
    monkeypatch.setattr(bundle, "rejected_days", lambda: {date(2024, 3, 4)})
    d, _ = _hub_single("2024-05-13", "2024-05-15")
    notes = gap_notes(d, Gaps(whole=[date(2024, 3, 4), date(2024, 3, 5)]))
    assert len(notes) == 2
    assert "모든 지역" in notes[0] and "2024-03-04" in notes[0]
    assert "2024-03-05" in notes[1] and "자료가 없는" in notes[1]


def test_빈_칸_찾기는_하루_통째와_지역별을_나눈다():
    import pandas as pd

    from oreum.pipeline import panel_gaps

    p = make_panel(SynthConfig(start=date(2024, 1, 1), days=5), 1).panel.assign(synthetic=False)
    dates = pd.to_datetime(p["date"]).dt.date
    some = p["emd_cd"].iloc[0]
    p = p[(dates != date(2024, 1, 3)) & ~((dates == date(2024, 1, 2)) & (p["emd_cd"] == some))]
    g = panel_gaps(p, date(2024, 1, 1), date(2024, 1, 5))
    assert g.whole == [date(2024, 1, 3)] and g.by_emd == {some: [date(2024, 1, 2)]}
    assert g.emd_in(date(2024, 1, 3), date(2024, 1, 5)) == []


def test_비교_지역에_빈_날이_있으면_그_지역만_알린다():
    from oreum.pipeline import Gaps, gap_compare_notes

    g = Gaps(by_emd={"50110320": [date(2025, 3, 9)]})
    assert gap_compare_notes(g, ["50130250"]) == []
    (n,) = gap_compare_notes(g, ["50130250", "50110320"])
    assert n.startswith("비교 지역 추자면:") and n.endswith("2025-03-09")


def test_제주_전체는_빈_날이_있는_지역만_올해와_예년에서_빼고_비교한다(monkeypatch):
    """전에는 한 지역이 하루만 비어도 도 전체 이례성이 통째로 나오지 않았음 (2026-11-10)."""
    import pandas as pd

    from oreum import pipeline

    form = {**SINGLE, "kind": "islandwide", "targets": [],
            "period_range": {"start": "2026-11-01", "end": "2026-11-30"}}  # fmt: skip
    d = draft_from_form(form, "q")
    c = plan_check(d, R, today=TODAY, hub_coverage=FULL_HUB)
    days = (c.fetch_range.end - c.fetch_range.start).days + 1
    sp = make_panel(SynthConfig(start=c.fetch_range.start, days=days), 7)
    panel = sp.panel.assign(synthetic=False)
    hole = (pd.to_datetime(panel["date"]).dt.date == date(2025, 11, 10)) & (panel["emd_cd"] == "50110320")
    panel = panel[~hole].reset_index(drop=True)
    monkeypatch.setattr(pipeline, "load_panel", lambda *a, **k: (panel, None))
    a = pipeline.analyze(d, c, R)
    assert a.anomaly is not None and "추자면" not in {e.emd_nm for e in a.anomaly.by_emd}
    assert len(a.anomaly.by_emd) == 42
    assert any(n.startswith("제주 전체에서 뺀 지역: 추자면.") and "나머지 42곳" in n for n in a.notes)


def test_목록은_내가_만든_것만_보이고_나머지는_따로_찾아_지운다(tmp_path):
    """같은 PC를 여러 사람이 쓰면 앞 사람의 질문·판정이 다음 사람 사이드바에 보였음 (2026-11-10).
    켠 시각이 아니라 «이 화면이 만든 것»으로 가름: 서버를 켜 둔 채 사람이 바뀌어도 같게 (2026-11-11)."""
    from oreum.pipeline import list_runs, other_runs, remove_runs

    a = analyze(*planned(SINGLE), R, synthetic=True)
    finish(a, R, runs_dir=tmp_path, run_id="20261110-090000-aaaaaa")
    finish(a, R, runs_dir=tmp_path, run_id="20261110-100000-bbbbbb")
    mine = ["20261110-100000-bbbbbb"]
    assert [r.run_id for r in list_runs(tmp_path, only=mine)] == mine
    assert list_runs(tmp_path, only=[]) == []  # 아직 아무것도 만들지 않은 화면
    old = other_runs(mine, tmp_path)
    assert old == [tmp_path / "20261110-090000-aaaaaa"]
    assert remove_runs(old, tmp_path) > 0
    assert [r.run_id for r in list_runs(tmp_path)] == ["20261110-100000-bbbbbb"]  # 이번 것은 그대로


ISLAND = {"question": "q", "kind": "islandwide", "metric_id": "pop_visit", "dataset_ids": ["hub:583"],
          "targets": [], "period": "D"}  # fmt: skip


def _island(start: str, end: str):
    from oreum.schema.plan import PlanDraft

    d = PlanDraft.model_validate({**ISLAND, "fetch_range": {"start": start, "end": end}})
    return d, plan_check(d, R)


def test_제주_전체는_필요한_날만_남겨도_결과가_같다():
    """보는 기간과 예년 같은 기간만 받기로 한 근거: 그 사이 날은 이례성·현황 계산에 쓰이지 않음
    (2026-11-13)."""
    import pandas as pd

    from oreum import pipeline

    d, c = _island("2024-07-01", "2024-08-31")
    assert len(c.fetch_windows) == R.anomaly.years + 1
    full = analyze(d, c, R, synthetic=True)
    orig = pipeline.load_panel

    def only_wanted(*a, **k):
        panel, rain = orig(*a, **k)
        keep = pd.to_datetime(panel["date"]).dt.date.map(c.wanted)
        assert 0 < keep.sum() < len(panel) / 4  # 넷 중 셋 넘게 덜어 냄
        return panel[keep].reset_index(drop=True), rain

    pipeline.load_panel = only_wanted
    try:
        part = analyze(d, c, R, synthetic=True)
    finally:
        pipeline.load_panel = orig
    assert full.anomaly is not None and part.anomaly == full.anomaly
    assert part.status == full.status and part.notes == full.notes and not part.errors


def test_제주_전체는_허브에서_예년_같은_기간만_받아_끝까지_분석한다(
    monkeypatch, tmp_path, bundle_from_2023_11
):
    """(내장이 2023-11-01부터일 때) 2026년 여름을 보면 내장에 없는 것은 2023년 여름뿐: 62일(434회)만
    받고, 그 사이(2023-09~10)를
    받지 않았다고 빈 날로 알리지 않음. 전에는 2023-07-01~10-31을 통째로(861회) 받으려 했음 (2026-11-13)."""
    from oreum.data import hub, refs
    from oreum.pipeline import hub_gap, hub_over_quota

    class Api:
        calls = 0

        def __call__(self, api, key, params):
            Api.calls += 1
            rows = [
                {"baseDate": params["startDate"], "city": e.city, "emd": e.emd_nm, "gender": g, "ageGroup": a,
                 "resdPop": "2", "workPop": "1", "visitPop": "3"}
                for e in refs.emd().itertuples() for g in ("남", "여") for a in range(8)
            ]  # fmt: skip
            n = params["number"]
            return {"totCnt": len(rows), "hasMore": n * hub.PAGE < len(rows),
                    "data": rows[(n - 1) * hub.PAGE : n * hub.PAGE]}  # fmt: skip

    monkeypatch.setattr(hub, "HUB_CACHE", tmp_path)
    monkeypatch.setattr(hub, "call", Api())
    monkeypatch.setattr(hub, "hub_key", lambda: "k-test")
    d, c = _island("2026-07-01", "2026-08-31")
    assert c.hub_calls_needed == 62 * 7 and not hub_over_quota(c)
    assert hub_gap(d, c, R)[0] is not None  # 보충을 끄면 2023년 여름이 없어 막힘
    a = analyze(d, c, R, allow_network=True)
    assert Api.calls == 62 * 7
    got = sorted(p.stem for p in (tmp_path / "pop").glob("*.csv"))
    assert (got[0], got[-1], len(got)) == ("20230701", "20230831", 62)
    assert a.anomaly is not None and a.anomaly.years == [2023, 2024, 2025] and a.status is not None
    assert not any(
        "2023-09" in n or "2023-10" in n for n in a.notes
    )  # 받지 않은 사이 기간을 빈 날로 알리지 않음
    assert hub_gap(d, c, R) == (None, None)  # 받아 둔 뒤에는 보충을 꺼도 됨


def test_효과_판정_보고서의_그림은_결론을_제목으로_하고_읽는_법이_붙는다(tmp_path):
    """2026-11-18 사용자: 그림만 보고는 무슨 내용인지 알기 어려웠음. 제목이 «추이 (지수)»였고, 13개월을 그린
    그림에서 나흘짜리 사건 기간은 가는 띠 하나였고, 수준 그림은 지수 그림과 같은 모양이었음."""
    from docx import Document

    from oreum.report import messages as msg

    a = analyze(*planned(SINGLE), R, synthetic=True)
    assert a.event_path
    result, _ = finish(a, R, runs_dir=tmp_path, run_id="f")
    names = {p.name for p in result.files}
    # 사건 앞뒤만 크게 그린 그림이 들어가고, 수준 그림은 빠짐
    assert {"fig_event.png", "fig_placebo.png", "fig_index.png"} <= names and "fig_level.png" not in names
    texts = [p.text for p in Document(str(tmp_path / "f" / "report.docx")).paragraphs if p.text.strip()]
    caps = [t for t in texts if t.startswith("[그림 ")]
    assert caps == [
        msg.REPORT_FIG.format(n=i, title=msg.FILE_KIND[k])
        for i, k in enumerate(("fig_event", "fig_placebo", "fig_index"), 1)
    ]
    # 그림 번호 줄 바로 아래에 읽는 법 (전체 기간 그림은 참고 그림이라고 밝힘)
    for cap, key in zip(caps, ("fig_event", "fig_placebo", "fig_index_whole"), strict=True):
        assert texts[texts.index(cap) + 1] == msg.FIG_READ[key]
    assert result.gate.passed


def test_그림_안의_제목과_축_이름은_읽는_사람의_말이다():
    from oreum.report import figures
    from oreum.report import messages as msg

    assert figures.index_label("방문인구") == "기간 평균을 100으로 본 방문인구"
    assert figures.index_label("방문인구", each=True) == "지역마다 자기 기간 평균을 100으로 본 방문인구"
    assert figures.index_label() == "기간 평균을 100으로 본 값"
    assert msg.FIG_TITLE_EVENT.format(pct=28.4, more="많았") == "사건 기간에 비교 지역보다 28.4% 많았습니다"
    for text in (*msg.FIG_READ.values(), msg.FIG_TITLE_WHOLE, msg.FIG_TITLE_TREND, msg.FIG_TITLE_LEVEL):
        assert "지수" not in text and "수준" not in text  # 분석하는 사람의 말을 쓰지 않음
