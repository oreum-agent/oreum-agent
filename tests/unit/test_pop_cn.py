"""중국인 방문인구(허브 589)를 계획·분석에 연결: 명세, 계획 점검, 내장만 쓰기, 두 달 빈 구간."""

from datetime import date

import pytest

from oreum import pipeline
from oreum.data import bundle
from oreum.plan.check import analyzable, plan_check
from oreum.plan.form import draft_from_form
from oreum.report import messages as msg
from oreum.report.render import limits_for
from oreum.rules import default_rules
from oreum.spec import get_spec, metric_column, metric_label, search_spec

TODAY = date(2026, 11, 16)
HOLE = "2025-04-01 ~ 2025-05-31"


def draft(kind: str, start: str, end: str, region: str = "성산읍", rain: bool = True):
    island = kind == "islandwide"
    form = {
        "kind": kind,
        "metric_id": "pop_visit_cn",
        "dataset_ids": ["hub:589"],
        "period": "D",
        "targets": [] if island else [{"emd_nm": region, "start": start, "end": end}],
        "period_range": {"start": start, "end": end} if island else None,
        "direction": "two",
        "commercial": False,
        "rain_use": rain,
    }
    return draft_from_form(form, "시험")


def checked(kind: str, start: str, end: str, **kw):
    d = draft(kind, start, end, **kw)
    return d, plan_check(d, default_rules(), today=TODAY)


def holes(check):
    return [(p.severity, p.field) for p in check.problems if p.code == "DATA_HOLE"]


def test_명세의_지표와_이름():
    ds = get_spec("hub:589")
    assert ds.metrics == list(bundle.CN_METRICS) and ds.source == "hub" and ds.grade == "O"
    assert analyzable(ds)
    assert metric_column(ds, "pop_visit_cn") == "visitPop"
    assert metric_label("hub:589", "pop_visit_cn") == "중국인 방문인구"
    # 같은 칼럼 이름이어도 내국인 데이터의 지표는 그대로
    assert metric_column(get_spec("hub:583"), "pop_visit") == "visitPop"
    assert metric_label("hub:583", "pop_visit") == "방문인구"


def test_중국인으로_찾으면_나오고_방문객으로_찾으면_내국인이_앞이다():
    assert search_spec("중국인 관광객")[0].id == "hub:589"
    assert search_spec("성산읍 방문객")[0].id == "hub:583"


def test_내장_기간_안의_효과_계획은_바로_분석한다():
    d, c = checked("single", "2024-10-01", "2024-10-07")
    assert c.ok and c.hub_calls_needed == 0 and c.files.auto == 1 and holes(c) == []
    assert pipeline.hub_gap(d, c, default_rules()) == (None, None)
    a = pipeline.analyze(d, c, default_rules(), allow_network=True)
    assert a.effect is not None and a.status is not None and not a.errors
    assert a.dataset_name == "읍면동 단위 외국인 단기체류 유동인구 (중국)"
    assert a.data_start >= date(2023, 7, 1) and a.data_end <= date(2026, 8, 31)


def test_내장_밖은_인터넷_보충을_켜도_막고_켜라는_안내를_하지_않는다(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("중국인 방문인구는 허브를 부르지 않아야 함")

    monkeypatch.setattr(pipeline, "fetch_hub", no_network)
    d, c = checked("status", "2026-09-01", "2026-09-30")
    assert not pipeline.fetchable("pop_visit_cn") and pipeline.fetchable("pop_visit")
    block, _ = pipeline.hub_gap(d, c, default_rules())
    assert block and "내장 데이터" in block
    after = pipeline.offline_check(default_rules(), network=True)(d, c)
    problem = next(p for p in after.problems if p.code == "HUB_OFFLINE")
    assert not after.ok and "인터넷" not in problem.detail and not any("인터넷" in s for s in problem.suggest)
    with pytest.raises(pipeline.NotReady):
        pipeline.analyze(d, c, default_rules(), allow_network=True)


def test_내국인은_보충을_켜면_점검을_덧붙이지_않는다():
    """offline_check를 늘 붙이게 바꿨으므로, 보충을 켠 내국인 계획은 전처럼 그대로 지나가야 함."""
    form = {"kind": "status", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
            "targets": [{"emd_nm": "성산읍", "start": "2026-09-01", "end": "2026-09-30"}],
            "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    d = draft_from_form(form, "시험")
    c = plan_check(d, default_rules(), today=TODAY)
    assert pipeline.offline_check(default_rules(), network=True)(d, c) is c
    assert not pipeline.offline_check(default_rules())(d, c).ok  # 보충을 끄면 전처럼 막음


def test_보는_기간이_모두_빈_구간이면_막는다():
    d, c = checked("single", "2025-04-10", "2025-04-15")
    assert not c.ok and holes(c) == [("error", "targets")]
    assert HOLE in next(p.detail for p in c.problems if p.code == "DATA_HOLE")
    assert pipeline.hub_dropped(d, c) == []  # 막힌 계획에 «뺀 날» 안내를 겹쳐 내지 않음


def test_보는_기간_일부가_빈_구간이면_알리고_남은_날로_계산한다():
    d, c = checked("status", "2025-03-01", "2025-06-30")
    assert c.ok and holes(c) == [("warn", "targets")]
    a = pipeline.analyze(d, c, default_rules())
    note = msg.DAYS_HUB_HOLE.format(start="2025-04-01", end="2025-05-31", n=61)
    assert note in a.notes  # 61일을 하나씩 늘어놓지 않고 한 줄
    assert not any(n.startswith(msg.DAYS_NO_DATA[:12]) for n in a.notes)
    assert a.status is not None
    assert note not in pipeline.hub_dropped(d, c)  # 계획 확인 화면은 점검(DATA_HOLE)이 알림


def test_사건_전_기간이_빈_구간에_걸려도_판정한다():
    """엔진은 빈 날을 빼고 계산함 (2026-11-16 실측: 사건 전 12개월이 구멍에 걸친 2025-09 사건도 판정)."""
    d, c = checked("single", "2025-09-20", "2025-09-28")
    assert c.ok and holes(c) == [("warn", "fetch_range")]
    a = pipeline.analyze(d, c, default_rules())
    assert a.effect is not None and not a.errors
    assert a.effect.verdict != "undecidable" or a.effect.undecidable_reasons


def test_전년_같은_달이_빈_구간이면_전년_대비만_빠진다():
    d, c = checked("status", "2026-04-01", "2026-05-31")
    assert c.ok and holes(c) == [("warn", "fetch_range")]
    a = pipeline.analyze(d, c, default_rules())
    assert a.status is not None and a.status.total_growth_pct is None


def test_빈_구간과_상관없는_계획은_알리지_않는다():
    _, c = checked("status", "2026-07-01", "2026-08-31")
    assert c.ok and holes(c) == []
    _, c = checked("islandwide", "2026-07-01", "2026-08-31")  # 예년 같은 기간(7~8월)만 씀
    assert c.ok and holes(c) == []


def test_제주_전체는_예년_자료가_있는_기간이면_된다():
    d, c = checked("islandwide", "2026-07-01", "2026-08-31")
    a = pipeline.analyze(d, c, default_rules(), allow_network=True)
    assert a.anomaly is not None and a.status.total_growth_pct is not None


def test_한계에_추정값과_중국만이라는_말이_들어간다():
    assert limits_for("hub:589", "status") == [msg.LIMIT_POP_ESTIMATE, msg.LIMIT_CN_ONLY]
    assert limits_for("hub:583", "status") == [msg.LIMIT_POP_ESTIMATE]


def test_새_데이터는_명세_맨_뒤라_전에_나간_재방문_코드가_그대로다():
    """재방문 코드는 명세 사전의 순번으로 데이터를 적음. 앞에 끼우면 센터 71종의 코드가 다른 데이터로 풀림."""
    from oreum.spec import load_spec

    ids = [d.id for d in load_spec()]
    assert ids[:3] == ["hub:583", "hub:613", "hub:612"] and ids[3] == "center:1-01"
    assert ids[-1] == "hub:589" and all(i.startswith("center:") for i in ids[3:-1])


def test_AI_머리말의_보충_꺼짐은_점검을_붙였는지가_아니라_따로_받는다():
    """화면은 보충을 켜도 점검을 붙임 (허브에서 받지 않는 데이터가 있어). 그때 «꺼짐»이라 적으면 틀림."""
    from oreum.plan.loop import PlanSession

    extra = pipeline.offline_check(default_rules(), network=True)
    on = PlanSession(None, default_rules(), extra_check=extra, offline=False)
    assert on.offline is False
    assert PlanSession(None, default_rules(), extra_check=extra).offline is True  # 주지 않으면 전과 같음
    assert PlanSession(None, default_rules()).offline is False


def test_AI_머리말에_중국인_방문인구_기간과_쓰는_법이_있다():
    from oreum.plan.loop import _header

    head = _header(date(2026, 11, 16), bundle.coverage())
    assert "hub:589" in head and "pop_visit_cn" in head and "2023-07-01 ~ 2026-08-31" in head
    assert "2025-04-01 ~ 2025-05-31은 허브에 자료 없음" in head
    assert "중국인만" in head and "단기체류 외국인 유동인구(읍면동)" in head and "hub:583" in head
    assert head.index("허브 유동인구 데이터 기간") < head.index("hub:589") < head.index("센터 데이터 기간")
