"""국가를 합친 외국인 유동인구(허브 589)를 계획·분석에 연결: 하루치 검사, 내장 파일, 명세, 한계, AI 머리말.

중국인 방문인구(test_bundle_cn·test_pop_cn)와 같은 길을 타므로 여기서는 새 묶음에서 달라지는 것만 봅니다.
"""

from datetime import date

import pytest

from oreum import pipeline
from oreum.analysis.facts import has_total, unit_of
from oreum.data import bundle, hub, refs
from oreum.plan.check import analyzable, plan_check
from oreum.plan.form import draft_from_form
from oreum.report import messages as msg
from oreum.report.render import limits_for
from oreum.rules import default_rules
from oreum.spec import get_spec, load_spec, metric_column, metric_label, search_spec

TODAY = date(2026, 11, 17)
HOLE = "2025-04-01 ~ 2025-05-31"
# 묶음 이름 → (지표, 명세 id, 화면 이름, 한계 한 줄)
CASES = {
    "pop_fs": ("pop_visit_fs", "hub:589-all", "단기체류 외국인 방문인구", msg.LIMIT_FOREIGN_SHORT),
    "pop_fl": ("pop_resident_fl", "hub:590", "장기체류 외국인 거주인구", msg.LIMIT_FOREIGN_LONG),
}
NAMES = list(CASES)


def raw_day(
    spec: bundle.ForeignBundle, day: str = "20260715", nations=("중국", "일본", "미국")
) -> list[dict]:
    """허브 원본 모양의 하루치 (가상 값). 국가마다 43행, 값은 국가 순번 + 1."""
    other = [c for c in ("visitPop", "resdPop", "workPop") if c != spec.src]
    return [
        {"baseDate": day, "nationality": n, "city": e.city, "emd": e.emd_nm, spec.src: str(i + 1),
         **{c: "999" for c in other}}
        for i, n in enumerate(nations)
        for e in refs.emd().itertuples()
    ]  # fmt: skip


def draft(name: str, kind: str, start: str, end: str, region: str = "성산읍"):
    metric, dataset, _, _ = CASES[name]
    island = kind == "islandwide"
    form = {
        "kind": kind,
        "metric_id": metric,
        "dataset_ids": [dataset],
        "period": "D",
        "targets": [] if island else [{"emd_nm": region, "start": start, "end": end}],
        "period_range": {"start": start, "end": end} if island else None,
        "direction": "two",
        "commercial": False,
        "rain_use": True,
    }
    return draft_from_form(form, "시험")


def checked(name: str, kind: str, start: str, end: str, **kw):
    d = draft(name, kind, start, end, **kw)
    return d, plan_check(d, default_rules(), today=TODAY)


def holes(check):
    return [(p.severity, p.field) for p in check.problems if p.code == "DATA_HOLE"]


@pytest.mark.parametrize("name", NAMES)
def test_하루치는_국가를_더해_행정동_43행(name):
    spec = bundle.FOREIGN[name]
    day = bundle.aggregate_foreign_day(raw_day(spec), spec)
    assert day.dropped == {} and len(day.frame) == 43
    assert list(day.frame.columns) == ["date", "emd_cd", spec.col]
    assert (day.frame[spec.col] == 6).all()  # 1 + 2 + 3: 다른 칼럼(999)은 더하지 않음
    assert set(day.frame["date"]) == {"2026-07-15"}


@pytest.mark.parametrize("name", NAMES)
def test_작은_국가의_행이_없는_지역은_있는_국가만_더하고_행이_하나도_없으면_그_지역만_뺀다(name):
    spec = bundle.FOREIGN[name]
    rows = [r for r in raw_day(spec) if not (r["emd"] == "우도면" and r["nationality"] != "중국")]
    day = bundle.aggregate_foreign_day(rows, spec)
    udo = refs.emd().set_index("emd_nm").loc["우도면", "emd_cd"]
    assert day.dropped == {} and day.frame.set_index("emd_cd").loc[udo, spec.col] == 1
    day = bundle.aggregate_foreign_day([r for r in raw_day(spec) if r["emd"] != "우도면"], spec)
    assert day.dropped == {udo: "행 없음"} and len(day.frame) == 42


@pytest.mark.parametrize("name", NAMES)
def test_표가_이상하면_하루를_뺀다(name):
    spec = bundle.FOREIGN[name]
    bad = {
        "빈 날": [],
        "날짜가 여러 개": raw_day(spec, "20260715") + raw_day(spec, "20260716"),
        "국가를 고르지 않고": raw_day(spec, nations=("중국",)),  # 한 국가만 받은 표를 잘못 넣음
        "모르는 행정동": [*raw_day(spec), {**raw_day(spec)[0], "emd": "없는동"}],
        "두 번": raw_day(spec) + raw_day(spec)[:1],
    }
    for why, rows in bad.items():
        with pytest.raises(bundle.BundleError, match=why):
            bundle.aggregate_foreign_day(rows, spec)
    rows = raw_day(spec)
    rows[0][spec.src] = "많음"
    with pytest.raises(ValueError):
        bundle.aggregate_foreign_day(rows, spec)


@pytest.mark.parametrize("name", NAMES)
def test_내장_파일은_표준_패널로_읽히고_내국인과_같은_기간에_두_달이_비어_있다(name):
    metric, dataset, _, _ = CASES[name]
    panel = bundle.load_pop(metric)
    assert list(panel.columns) == bundle.PANEL_COLUMNS
    assert set(panel["source_id"]) == {dataset} and set(panel["grade"]) == {"O"}
    assert set(panel["metric_id"]) == {metric} and not panel["synthetic"].any()
    assert panel["value"].notna().all() and (panel["value"] >= 0).all()
    # 내국인과 같은 기간 (2026-11-18 오전: 외국인도 2019-01-01부터 넣음. 전에는 2023-07-01부터)
    assert bundle.coverage(name=name) == bundle.coverage() == (date(2019, 1, 1), date(2026, 8, 31))
    # 허브가 통째로 비운 날: 2022-08-31, 2023-01-29 ~ 31 (0줄), 2025-04 ~ 05 (응답 500)
    assert bundle.holes(name=name) == [
        (date(2022, 8, 31), date(2022, 8, 31)),
        (date(2023, 1, 29), date(2023, 1, 31)),
        (date(2025, 4, 1), date(2025, 5, 31)),
    ]
    m = bundle.manifest()[name]
    assert m["dataset_id"] == dataset and m["n_days"] == 2735
    assert [r["file"] for r in m["rejected"]] == [
        "20220831.csv",
        "20230129.csv",
        "20230130.csv",
        "20230131.csv",
    ]
    assert bundle.bundle_name(metric) == name and hub.dataset_name(dataset) == name


def test_국가를_합친_방문인구는_같은_날_중국인_방문인구보다_작지_않다():
    """같은 589를 중국만 받은 것과 열 국가를 더한 것: 모든 날·행정동에서 합이 중국보다 크거나 같아야 함."""
    cn = bundle.load_pop("pop_visit_cn").set_index(["date", "emd_cd"])["value"]
    fs = bundle.load_pop("pop_visit_fs").set_index(["date", "emd_cd"])["value"]
    # 중국인 칸이 있는 날·행정동에는 합친 값도 있음. 거꾸로는 아님: 2020 ~ 2022년에는 다른 나라 방문자만
    # 있고 중국인 줄이 없는 날이 많음 (2026-11-18 앞 기간을 넣으며 확인)
    both = cn.index.intersection(fs.index)
    assert len(both) == len(cn) <= len(fs) and (fs[both] >= cn[both] - 0.01).all()
    recent = cn.index.get_level_values("date") >= date(2023, 7, 1)
    assert (
        recent.sum() == (fs.index.get_level_values("date") >= date(2023, 7, 1)).sum()
    )  # 2023-07부터는 짝이 맞음
    assert 0.55 < cn.sum() / fs.sum() < 0.75  # 중국 비중 약 64% (2026-11-17 점검)


@pytest.mark.parametrize("name", NAMES)
def test_명세의_지표와_이름_단위(name):
    metric, dataset, label, _ = CASES[name]
    ds = get_spec(dataset)
    assert ds.metrics == [metric] and ds.source == "hub" and ds.grade == "O" and analyzable(ds)
    assert metric_column(ds, metric) == bundle.FOREIGN[name].src
    assert metric_label(dataset, metric) == label
    assert unit_of(metric) == ""  # 값은 말하되 «명»을 붙이지 않음
    # 중국인·내국인 데이터의 지표는 그대로
    assert metric_label("hub:589", "pop_visit_cn") == "중국인 방문인구"
    assert metric_label("hub:583", "pop_visit") == "방문인구"


def test_방문인구는_기간_합계를_말하고_거주인구는_말하지_않는다():
    """거주인구는 같은 사람을 날마다 다시 세는 값이라 더하면 뜻이 없음 (내국인 거주인구와 같게)."""
    assert has_total("pop_visit_fs") and not has_total("pop_resident_fl")
    d, c = checked("pop_fl", "status", "2026-01-01", "2026-06-30")
    a = pipeline.analyze(d, c, default_rules())
    assert a.facts is not None and a.facts.mean > 0


def test_거주인구에는_근무_방문_칼럼이_지표로_뜨지_않는다():
    assert get_spec("hub:590").metrics == ["pop_resident_fl"]
    assert [c.en for c in get_spec("hub:590").columns if c.role == "value"] == ["resdPop"]


def test_외국인_주민으로_찾으면_거주인구가_나온다():
    assert search_spec("한림읍 외국인 주민이 늘었나")[0].id == "hub:590"
    assert search_spec("외국인")[0].id == "hub:589-all"


def test_AI_머리말에_거주인구와_효과_질문에는_쓰지_않는다는_말이_있다():
    from oreum.plan.loop import _header

    head = _header(TODAY, bundle.coverage())
    assert "hub:590, 지표 pop_resident_fl" in head and "외국인 주민" in head
    assert "행사·축제 효과를 물으면 이 데이터가 아니라" in head
    assert head.index("hub:589-all") < head.index("hub:590") < head.index("센터 데이터 기간")


def test_외국인으로_찾으면_나오고_중국인과_방문객은_전과_같다():
    assert search_spec("성산읍 외국인 관광객")[0].id == "hub:589-all"
    assert search_spec("중국인 관광객")[0].id == "hub:589"
    assert search_spec("성산읍 방문객")[0].id == "hub:583"


@pytest.mark.parametrize("name", NAMES)
def test_내장_기간_안의_현황은_바로_분석하고_더_읽어_낸_값이_나온다(name):
    d, c = checked(name, "status", "2026-01-01", "2026-06-30")
    assert c.ok and c.hub_calls_needed == 0 and c.files.auto == 1
    assert holes(c) == [("warn", "fetch_range")]  # 전년 같은 기간(2025-01~06)에 빈 두 달
    a = pipeline.analyze(d, c, default_rules(), allow_network=True)
    assert a.status is not None and not a.errors and a.facts is not None
    assert a.dataset_name == bundle.FOREIGN[name].name_ko
    assert a.facts.peak and len(a.facts.months) == 6


@pytest.mark.parametrize("name", NAMES)
def test_내장_밖은_인터넷_보충을_켜도_허브를_부르지_않고_막는다(name, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("외국인 유동인구는 허브를 부르지 않아야 함")

    monkeypatch.setattr(pipeline, "fetch_hub", no_network)
    d, c = checked(name, "status", "2026-09-01", "2026-09-30")
    assert not pipeline.fetchable(CASES[name][0])
    block, _ = pipeline.hub_gap(d, c, default_rules())
    assert block and "내장 데이터" in block
    after = pipeline.offline_check(default_rules(), network=True)(d, c)
    problem = next(p for p in after.problems if p.code == "HUB_OFFLINE")
    assert not after.ok and "인터넷" not in problem.detail
    with pytest.raises(pipeline.NotReady):
        pipeline.analyze(d, c, default_rules(), allow_network=True)


@pytest.mark.parametrize("name", NAMES)
def test_빈_구간은_중국인_방문인구와_같게_다룬다(name):
    d, c = checked(name, "status", "2025-04-10", "2025-04-15")
    assert not c.ok and holes(c) == [("error", "targets")]
    assert HOLE in next(p.detail for p in c.problems if p.code == "DATA_HOLE")
    d, c = checked(name, "status", "2025-03-01", "2025-06-30")
    assert c.ok and holes(c) == [("warn", "targets")]
    a = pipeline.analyze(d, c, default_rules())
    assert msg.DAYS_HUB_HOLE.format(start="2025-04-01", end="2025-05-31", n=61) in a.notes
    _, c = checked(name, "status", "2026-07-01", "2026-08-31")
    assert c.ok and holes(c) == []


def test_방문인구는_효과_판정도_된다():
    d, c = checked("pop_fs", "single", "2024-10-01", "2024-10-07")
    assert c.ok and holes(c) == []
    a = pipeline.analyze(d, c, default_rules(), allow_network=True)
    assert a.effect is not None and not a.errors


@pytest.mark.parametrize("name", NAMES)
def test_한계에_추정값과_누구를_센_값인지가_들어간다(name):
    _, dataset, _, limit = CASES[name]
    assert limits_for(dataset, "status") == [msg.LIMIT_POP_ESTIMATE, limit]
    assert "외국인" in limit
    assert limits_for("hub:589", "status") == [msg.LIMIT_POP_ESTIMATE, msg.LIMIT_CN_ONLY]
    assert limits_for("hub:583", "status") == [msg.LIMIT_POP_ESTIMATE]
    assert limits_for("center:1-19", "status") == []


def test_새_데이터는_명세_맨_뒤에_차례로_붙어_전에_나간_재방문_코드가_그대로다():
    ids = [d.id for d in load_spec()]
    assert ids[:3] == ["hub:583", "hub:613", "hub:612"] and ids[3] == "center:1-01"
    assert ids.index("hub:589") == 74 and all(i.startswith("center:") for i in ids[3:74])
    assert ids[75:] == [dataset for _, dataset, _, _ in CASES.values()]


def test_AI_머리말은_외국인이면_되묻지_않고_국가를_합친_데이터를_쓰게_한다():
    from oreum.plan.loop import _header

    head = _header(TODAY, bundle.coverage())
    assert "hub:589-all" in head and "pop_visit_fs" in head and "되묻지 말고" in head
    assert "hub:589, 지표 pop_visit_cn" in head and "«중국인»을 말하면" in head
    assert "2025-04-01 ~ 2025-05-31은 허브에 자료 없음" in head and "인터넷 보충으로 늘릴 수 없음" in head
    assert "hub:583" in head and "센터 «단기체류 외국인 유동인구(읍면동)» CSV" not in head
    assert (
        head.index("허브 유동인구 데이터 기간") < head.index("hub:589-all") < head.index("센터 데이터 기간")
    )


def test_국가를_합친_묶음이_없는_PC에서는_머리말이_전처럼_중국인만_안내한다(monkeypatch):
    from oreum.plan import loop

    real = bundle.coverage

    def without_fs(*a, name="pop", **k):
        return None if name == "pop_fs" else real(name=name)

    monkeypatch.setattr(bundle, "coverage", without_fs)
    lines = "\n".join(loop.cn_lines())
    assert "hub:589-all" not in lines and "ask_user로 묻습니다: 중국인만 바로 보기(hub:589)" in lines


# ---------------------------------------------------------------- 2026-11-17 저녁에 고친 네 가지


def test_빈_달이_낀_기간은_자료가_있는_달끼리_비교한_전년_대비를_낸다():
    """2025-04~05가 비어, 그 달이 낀 기간(올해든 전년이든)은 전년 대비가 통째로 없었음."""
    d, c = checked("pop_fs", "status", "2026-01-01", "2026-06-30")
    a = pipeline.analyze(d, c, default_rules())
    s = a.status
    assert s.total_growth_pct is None and s.partial_growth is not None
    assert (s.partial_growth.months, s.partial_growth.of) == (4, 6)  # 1~3월, 6월
    # 손으로 다시 계산: 두 해 모두 자료가 있는 달의 합끼리
    panel = bundle.load_pop("pop_visit_fs")
    one = panel[panel["emd_nm"] == "성산읍"].set_index("date")["value"]

    def months_sum(year: int) -> float:
        return sum(
            one[date(year, m, 1) : date(year, m, 28 if m == 2 else 30)].sum() for m in (1, 2, 3, 6)
        ) + sum(one.get(date(year, m, 31), 0) for m in (1, 3))

    want = 100 * (months_sum(2026) / months_sum(2025) - 1)
    assert s.partial_growth.pct == pytest.approx(want, abs=0.001)
    assert pipeline.no_yoy_reason(a, doc=True) == msg.STATUS_NO_YOY_PARTIAL_DOC


def test_전체_전년_대비가_나오는_기간과_효과_판정에는_달끼리_비교한_값을_내지_않는다():
    d, c = checked("pop_fs", "status", "2026-07-01", "2026-08-31")
    a = pipeline.analyze(d, c, default_rules())
    assert a.status.total_growth_pct is not None and a.status.partial_growth is None
    d, c = checked("pop_fs", "single", "2024-10-01", "2024-10-07")
    a = pipeline.analyze(d, c, default_rules())
    assert a.status.partial_growth is None  # 효과 판정의 결과·기록은 그대로


def test_달끼리_비교한_전년_대비가_보고서와_지역_비교에_나온다(tmp_path):
    d, c = checked("pop_fl", "status", "2026-01-01", "2026-06-30", region="한림읍")
    a = pipeline.analyze(d, c, default_rules())
    res, _ = pipeline.finish(a, default_rules(), runs_dir=tmp_path, run_id="one")
    assert res.gate.passed
    from docx import Document

    text = "\n".join(p.text for p in Document(tmp_path / "one/report.docx").paragraphs)
    pg = a.status.partial_growth
    way = "늘었" if pg.pct >= 0 else "줄었"
    assert msg.FACT_GROWTH_PARTIAL_DOC.format(of=6, n=4, pct=abs(pg.pct), way=way) in text
    assert msg.STATUS_NO_YOY_PARTIAL_DOC in text and msg.STATUS_NO_YOY_DOC not in text


def test_유동인구_값에는_명을_붙이지_않고_사람_수가_아님을_알린다(tmp_path):
    import re

    from docx import Document

    for name, region in (("pop_fs", "성산읍"), ("pop_fl", "대정읍")):
        d, c = checked(name, "status", "2026-07-01", "2026-08-31", region=region)
        a = pipeline.analyze(d, c, default_rules())
        pipeline.finish(a, default_rules(), runs_dir=tmp_path, run_id=name)
        doc = Document(tmp_path / name / "report.docx")
        text = "\n".join(p.text for p in doc.paragraphs)
        assert not re.search(r"\d명", text), re.findall(r"\S*\d명\S*", text)
        assert msg.FACT_NOT_PEOPLE_DOC.strip() in text and "실제 인원의 여러 배로 나옵니다" in text


def test_거주인구로_효과를_판정하면_맞지_않는_지표라고_알린다():
    def steady(check):
        return [(p.severity, p.field) for p in check.problems if p.code == "STEADY_METRIC"]

    _, c = checked("pop_fl", "single", "2024-11-28", "2024-12-01", region="대정읍")
    assert c.ok and steady(c) == [("warn", "metric_id")]
    _, c = checked("pop_fl", "status", "2026-07-01", "2026-08-31")
    assert steady(c) == []
    _, c = checked("pop_fs", "single", "2024-11-28", "2024-12-01", region="대정읍")
    assert steady(c) == []
    form = {"kind": "single", "metric_id": "pop_resident", "dataset_ids": ["hub:583"], "period": "D",
            "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
            "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    c = plan_check(draft_from_form(form, "시험"), default_rules(), today=TODAY)
    assert steady(c) == [("warn", "metric_id")]  # 내국인 거주인구도 같게
    assert msg.PROBLEM_LABEL["STEADY_METRIC"]


def test_홀드아웃의_외국인_문항은_내장_외국인_데이터도_정답으로_받는다():
    import json

    from oreum.config import ROOT

    seen = {}
    for f in ("cases.jsonl", "cases2.jsonl", "cases3.jsonl"):
        for line in (ROOT / "tests/holdout" / f).read_text(encoding="utf-8").splitlines():
            c = json.loads(line)
            seen[c["id"]] = c
    for cid in ("H-09", "H-17", "S-13", "T-04", "T-14"):
        c = seen[cid]
        assert {"hub:589-all", "hub:589"} <= set(c["dataset_ids"]) and "pop_visit_fs" in c["metric_id"]
        assert (
            c["dataset_ids"][0].startswith("center:") and c["metric_id"][0] == "pop_visit"
        )  # 폼 경로는 그대로


def test_AI에_보내는_요청에_유동인구_값은_사람_수가_아니라는_안내가_붙는다():
    from oreum.llm import explain as ex

    hub = {"status": {"facts": {"mean": 1.0, "unit": ""}}}
    regions = {"status": {"by_region": [{"emd_nm": "애월읍", "facts": {"mean": 1.0, "unit": ""}}]}}
    won = {"status": {"facts": {"mean": 1.0, "unit": "원"}}}
    assert ex._unitless(hub) and ex._unitless(regions)
    assert not ex._unitless(won) and not ex._unitless({"status": {"facts": None}}) and not ex._unitless({})
    assert "사람 수가 아니라" in ex.NOT_PEOPLE_NOTE and "«몇 명»" in ex.NOT_PEOPLE_NOTE
