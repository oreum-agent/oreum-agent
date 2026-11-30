"""보고서 초점: AI가 질문을 보고 현황 보고서가 먼저 답할 것을 고름 (2026-11-17).

현황 보고서는 전년 대비·순위·가장 많은 달·평일과 주말·합계를 모두 계산합니다. 초점(계획의 focus)은 그 가운데
무엇을 첫 줄에 둘지를 정합니다: trend(추세, 기본) · when(시기) · where(지역 비교) · size(규모).
- 초점은 첫 줄과 순서만 바꿈. 추세이면 보고서가 초점이 생기기 전과 같음
- 맞지 않는 초점(지역이 한 곳인데 지역 비교, 현황이 아닌 계획)과 답할 값이 없는 초점은 추세로 돌아가
  보고서가 나옴
- 센터 데이터(반출 제한)는 초점이 무엇이든 합계·평균 값이 나가지 않음 (AI에 보내는 값·빈칸 목록에도 없음)
- AI가 한 일은 화면과 보고서에 표시하고, AI 없이 폼으로 분석하면 표시가 없음
"""

import json
from datetime import date
from types import SimpleNamespace as NS

import pytest
from docx import Document

from oreum.analysis.facts import fit_focus, has_total, llm_facts, unit_of
from oreum.config import ROOT, SYNTHETIC_DIR
from oreum.gate import gate_llm
from oreum.llm import explain as ex
from oreum.pipeline import analyze, draft_from_revisit, finish, limit_lines, revisit_plan, target_line
from oreum.plan.check import plan_check
from oreum.plan.form import draft_from_form
from oreum.plan.loop import PLAN_SCHEMA, PlanSession
from oreum.report import messages as msg
from oreum.report.render import (
    ReportInput,
    fmt_level,
    glance_lines,
    lead_fact,
    month_label,
    report_blocks,
    rest_facts,
    template_explanation,
    template_texts,
)
from oreum.report.revisit import decode, encode
from oreum.rules import default_rules

R = default_rules()
TODAY = date(2026, 11, 16)
HUB = {
    "kind": "status", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "period_range": None, "direction": "two", "commercial": False, "rain_use": False, "filters": [],
}  # fmt: skip
CENTER = {**HUB, "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M"}


def _targets(names, start="2025-09-01", end="2026-08-31"):
    return [{"emd_nm": n, "start": start, "end": end} for n in names]


def _planned(form):
    d = draft_from_form(form, "(폼 입력)")
    return d, plan_check(d, R, today=TODAY)


def _hub(names, focus):
    return analyze(*_planned({**HUB, "targets": _targets(names), "focus": focus}), R)


def _center(names, focus):
    from oreum.data.ingest import profile_csv

    d, c = _planned({**CENTER, "targets": _targets(names, "2025-01-01", "2025-06-30"), "focus": focus})
    return analyze(d, c, R, manifest=profile_csv(SYNTHETIC_DIR / "center" / "1-19", d, c))


def _with(a, focus):
    """같은 분석에 초점만 바꾼 것 (분석은 초점과 상관없이 같음)."""
    from dataclasses import replace

    return replace(a, plan=a.plan.model_copy(update={"focus": focus}))


@pytest.fixture(scope="module")
def one():
    return _hub(["한림읍"], "trend")


@pytest.fixture(scope="module")
def two():
    return _hub(["애월읍", "한림읍"], "trend")


@pytest.fixture(scope="module")
def center():
    return _center(["애월읍"], "trend")


def _inp(a, focus=None):
    return ReportInput(
        run_id="x", question="q", grade=a.grade, dataset_name=a.dataset_name, data_start=a.data_start,
        data_end=a.data_end, revisit_code="0" * 16, status=a.status, regions=a.regions, kind=a.plan.kind,
        summary=target_line(a.plan), limits=limit_lines(a, doc=True), facts=a.facts,
        region_facts=a.region_facts, unit=unit_of(a.plan.metric_id), sum_ok=has_total(a.plan.metric_id),
        focus=focus or a.plan.focus,
    )  # fmt: skip


def _docx_text(path) -> str:
    d = Document(str(path))
    cells = [c.text for t in d.tables for row in t.rows for c in row.cells]
    return "\n".join([*(p.text for p in d.paragraphs), *cells])


def _glance(a, focus, doc=False):
    return glance_lines(
        target=target_line(a.plan), kind=a.plan.kind, status=a.status, regions=a.regions, doc=doc,
        focus=focus, facts=a.facts, region_facts=a.region_facts, unit=unit_of(a.plan.metric_id),
        grade=a.grade, sum_ok=has_total(a.plan.metric_id),
    )  # fmt: skip


# ---------------------------------------------------------------- 계획: 초점 칸


def test_계획의_초점은_기본이_추세이고_도구_스키마에서_꼭_골라야_한다():
    assert draft_from_form({**HUB, "targets": _targets(["한림읍"])}, "q").focus == "trend"
    assert PLAN_SCHEMA["properties"]["focus"]["enum"] == ["trend", "when", "where", "size"]
    assert "focus" in PLAN_SCHEMA["required"]


@pytest.mark.parametrize(
    "focus, kind, n, want",
    [
        ("when", "status", 1, "when"),
        ("size", "status", 3, "size"),
        ("where", "status", 2, "where"),
        ("where", "status", 1, "trend"),  # 지역이 한 곳이면 비교할 것이 없음
        ("when", "single", 1, "trend"),  # 효과 판정에는 초점이 쓰이지 않음
        ("size", "islandwide", 0, "trend"),
    ],
)
def test_맞지_않는_초점은_추세로_돌아간다(focus, kind, n, want):
    assert fit_focus(focus, kind, n) == want


def test_폼_변환도_맞지_않거나_모르는_초점을_추세로_둔다():
    assert draft_from_form({**HUB, "targets": _targets(["한림읍"]), "focus": "where"}, "q").focus == "trend"
    assert draft_from_form({**HUB, "targets": _targets(["한림읍"]), "focus": "아무 말"}, "q").focus == "trend"
    assert (
        draft_from_form({**HUB, "targets": _targets(["애월읍", "한림읍"]), "focus": "where"}, "q").focus
        == "where"
    )
    effect = {**HUB, "kind": "single", "rain_use": True, "focus": "when",
              "targets": _targets(["대정읍"], "2024-11-28", "2024-12-01")}  # fmt: skip
    assert draft_from_form(effect, "q").focus == "trend"


def _use(name, args):
    return NS(type="tool_use", id=f"tu_{name}", name=name, input=args)


def _reply(*blocks):
    return NS(content=list(blocks), stop_reason="tool_use", usage=NS(input_tokens=100, output_tokens=20))


class FakePlan:
    def __init__(self, *responses):
        self.responses, self.messages = list(responses), self

    def create(self, **kw):
        return self.responses.pop(0)


def _ai_plan(form):
    client = FakePlan(_reply(_use("plan_check", form)), _reply(_use("submit_plan", form)))
    session = PlanSession(
        client, R, today=TODAY, hub_coverage=(date(2019, 1, 1), date(2026, 8, 31)), said_check=False
    )
    return session.start("한림읍에 관광객이 언제 제일 많이 오나")


def test_AI가_고른_초점이_계획에_담기고_기록에_남는다():
    res = _ai_plan({**HUB, "targets": _targets(["한림읍"]), "focus": "when"})
    assert res.status == "submitted" and res.draft.focus == "when"
    assert res.log.count("보고서 초점: 시기") == 1  # 점검·제출마다 되풀이되지 않음


def test_AI가_맞지_않는_초점을_골라도_계획은_제출되고_추세로_바뀐다():
    res = _ai_plan({**HUB, "targets": _targets(["한림읍"]), "focus": "where"})
    assert res.status == "submitted" and res.draft.focus == "trend"
    assert sum("지역 비교" in line and "맞지 않아" in line for line in res.log) == 1


def test_새_계획_프롬프트가_초점을_설명하고_견주다를_쓰지_않는다():
    from oreum.llm import load_prompt

    assert R.llm.plan_prompt == "plan.v10" and R.llm.explain_prompt == "explain.v5"
    plan = load_prompt("plan.v10")
    assert all(w in plan for w in ("focus", "when", "where", "size", "trend"))
    assert "초점을 고르려고 되묻지 않습니다" in plan
    assert "견주" not in plan and "견준" not in load_prompt("explain.v5")


# ---------------------------------------------------------------- 보고서: 초점에 따른 첫 줄과 순서


def test_추세_초점의_보고서는_초점이_생기기_전과_같다(one):
    before = glance_lines(target=target_line(one.plan), kind="status", status=one.status)
    assert _glance(one, "trend") == before
    inp = _inp(one, "trend")
    assert lead_fact(inp) is None
    assert template_explanation(inp).answer.startswith("전년 같은 기간보다")


def test_시기_초점이면_가장_많은_달이_첫_줄이고_같은_문장을_두_번_쓰지_않는다(one):
    f = one.facts
    inp = _inp(one, "when")
    peak, low = month_label(f.peak.month), month_label(f.low.month)
    answer = template_explanation(inp).answer
    assert answer.startswith(f"하루 평균으로 보면 {peak}이 가장 많았고 {low}이 가장 적었습니다.")
    assert answer not in [t for t, _ in rest_facts(inp)] and len(rest_facts(inp)) == 2  # 규모·요일만 뒤에
    rows = dict((label, text) for label, text, _ in _glance(one, "when"))
    assert rows[msg.GLANCE_FOCUS] == msg.FOCUS_TEXT["when"]
    assert rows[msg.GLANCE_RESULT].startswith(f"가장 많은 달 {peak}, 가장 적은 달 {low}, 전년 같은 기간 대비")


def test_규모_초점이면_합계와_평균이_첫_줄이다(one):
    f = one.facts
    inp = _inp(one, "size")
    # 유동인구 값에는 «명»을 붙이지 않고, 사람 수가 아님을 그 자리에서 알림 (2026-11-17)
    want = f"조회 기간 합계는 {fmt_level(f.total)}이고, 하루 평균 {fmt_level(f.mean)}입니다."
    assert template_explanation(inp).answer == want + msg.FACT_NOT_PEOPLE_DOC
    result = dict((label, text) for label, text, _ in _glance(one, "size", doc=True))[msg.GLANCE_RESULT]
    assert result.startswith(f"기간 합계 {fmt_level(f.total)}, 하루 평균 {fmt_level(f.mean)}, ")


def test_지역_비교_초점이면_지역_비교_표가_추이_그림_바로_뒤에_온다(two, tmp_path):
    def images(a, run):
        finish(a, R, runs_dir=tmp_path, run_id=run)
        return len(Document(str(tmp_path / run / "report.docx")).inline_shapes)

    assert images(_with(two, "where"), "w") == images(two, "t") == 6  # 같은 그림, 순서만 다름
    inp = _inp(two, "where")
    keys = ["fig_index", "fig_level", "tbl_yoy", "tbl_regions", "tbl_month", "tbl_dow"]
    pngs = {k: k.encode() for k in keys}
    order = [v.decode() for kind, v in report_blocks(inp, ["본문"], pngs, [], "출처") if kind == "img"]
    assert order[:2] == ["fig_index", "tbl_regions"]
    when = [
        v.decode()
        for kind, v in report_blocks(_inp(two, "when"), ["본문"], pngs, [], "출처")
        if kind == "img"
    ]
    assert when[:3] == ["fig_index", "tbl_month", "tbl_dow"]
    trend = [
        v.decode()
        for kind, v in report_blocks(_inp(two, "trend"), ["본문"], pngs, [], "출처")
        if kind == "img"
    ]
    assert trend == keys


def test_여러_지역의_시기_초점은_지역마다_가장_많은_달을_답한다(two):
    a, h = two.region_facts
    result = dict((label, text) for label, text, _ in _glance(two, "when"))[msg.GLANCE_RESULT]
    assert result.startswith(
        f"가장 많은 달: 애월읍 {month_label(a.peak.month)}, 한림읍 {month_label(h.peak.month)}"
        " / 애월읍 전년 대비"
    )
    assert template_explanation(_inp(two, "when")).answer.startswith("가장 많은 달은 애월읍")


def test_답할_값이_없는_초점은_추세_보고서로_나온다(center):
    """센터 데이터의 규모 초점: 합계·평균을 글로 낼 수 없어 첫 줄은 지금처럼 전년 대비."""
    inp = _inp(center, "size")
    assert lead_fact(inp) is None
    assert template_explanation(inp).answer == template_explanation(_inp(center, "trend")).answer
    trend = dict((label, text) for label, text, _ in _glance(center, "trend"))
    size = dict((label, text) for label, text, _ in _glance(center, "size"))
    assert size[msg.GLANCE_RESULT] == trend[msg.GLANCE_RESULT]
    assert size[msg.GLANCE_FOCUS] == msg.FOCUS_NO_ANSWER.format(name="규모")  # 답할 값이 없다고 알림


def test_센터_데이터의_시기_초점은_달_이름만_답한다(center, tmp_path):
    a = _with(center, "when")
    res, _ = finish(a, R, runs_dir=tmp_path, run_id="c")
    assert res.gate.passed and all(c.passed for c in res.gate.checks), res.gate.label
    f = a.facts
    assert (
        res.explanation.answer
        == f"{month_label(f.peak.month)}이 가장 많았고 {month_label(f.low.month)}이 가장 적었습니다."
    )
    assert not any(n.kind in {"level", "count"} for n in res.explanation.numbers)
    text = _docx_text(tmp_path / "c/report.docx")
    assert not [v for v in (fmt_level(f.total), fmt_level(f.mean), fmt_level(f.peak.total)) if v in text]


def test_초점을_고르지_않은_계획의_실행_기록은_예전과_같고_고르면_남는다(one, tmp_path):
    finish(one, R, runs_dir=tmp_path, run_id="t")
    finish(_with(one, "when"), R, runs_dir=tmp_path, run_id="w")
    trend = json.loads((tmp_path / "t/run.json").read_text(encoding="utf-8"))
    when = json.loads((tmp_path / "w/run.json").read_text(encoding="utf-8"))
    assert "focus" not in trend["plan"] and when["plan"]["focus"] == "when"
    skip = ("focus", "plan_id")
    assert {k: v for k, v in when["plan"].items() if k not in skip} == {
        k: v for k, v in trend["plan"].items() if k not in skip
    }


def test_재방문_코드에는_초점이_담기지_않아_다시_열면_추세다(one):
    a = _with(one, "when")
    code = encode(revisit_plan(a.plan, R))
    assert code == encode(revisit_plan(one.plan, R))
    assert draft_from_revisit(decode(code)).focus == "trend"


def test_효과_판정_보고서는_초점과_상관없이_같다(tmp_path):
    form = {
        **HUB,
        "kind": "single",
        "rain_use": True,
        "targets": _targets(["대정읍"], "2024-11-28", "2024-12-01"),
    }
    a = analyze(*_planned(form), R)
    assert a.plan.focus == "trend" and a.facts is None
    rows = glance_lines(target=target_line(a.plan), kind=a.plan.kind, effect=a.effect, status=a.status)
    assert msg.GLANCE_FOCUS not in [label for label, _, _ in rows]


# ---------------------------------------------------------------- AI 설명: 사실 덩어리 빈칸과 검사
# 달·지역 이름과 값을 따로 주지 않고 «2026년 8월이 가장 많았고 2025년 12월이 가장 적었»처럼 사실 한 덩어리로
# 줍니다. 처음에는 {peak_month}·{top_region}·{total}을 따로 주고 정해진 꼴만 방향 말을 허용했는데, 부정문과
# 뒤바뀐 짝이 검사를 통과했음 (2026-11-17 검토).


def _payload(a, focus):
    levels = a.grade == "O"
    unit, sum_ok = unit_of(a.plan.metric_id), has_total(a.plan.metric_id)
    return ex.build_payload(
        "한림읍에 관광객이 언제 제일 많이 오나", None, a.status, None, regions=a.regions,
        target=target_line(a.plan),
        facts=llm_facts(a.facts, unit, levels, sum_ok),
        region_facts=[llm_facts(f, unit, levels, sum_ok) for f in a.region_facts], focus=focus,
    )  # fmt: skip


def _problems(a, focus, text):
    payload = _payload(a, focus)
    return ex.raw_problems(text, payload, payload["question"], ex.slots(payload))


def test_공개_데이터는_달_주말_합계_덩어리를_쓸_수_있다(one):
    payload = _payload(one, "when")
    assert gate_llm(payload).passed and payload["focus"] == "when"
    slots = ex.slots(payload)
    f = one.facts
    peak, low = month_label(f.peak.month), month_label(f.low.month)
    assert slots["peak_fact"] == (f"{peak}이 가장 많았고 {low}이 가장 적었", [])
    text, nums = slots["size_fact"]
    assert text == f"조회 기간 합계는 {fmt_level(f.total)} 수준, 하루 평균은 {fmt_level(f.mean)} 수준이었"
    assert [n.kind for n in nums] == ["level", "level"]  # 보고서의 반출 점검이 보는 표지
    assert slots["weekend_fact"][0] == f"주말 하루 평균이 평일 하루 평균의 {f.weekend_ratio:.2f}배였"
    old = {"peak_month", "low_month", "total", "mean", "peak_ratio", "weekend_ratio", "weekend_direction"}
    assert not old & set(slots)  # 따로 조립할 수 있는 낱개 빈칸은 주지 않음


def test_센터_데이터는_AI에_보내는_값과_빈칸에_합계_평균_배수가_없다(center):
    payload = _payload(center, "size")
    assert gate_llm(payload).passed
    assert set(payload["status"]["facts"]) == {"period", "peak_month", "low_month"}
    slots = ex.slots(payload)
    assert "peak_fact" in slots and not {"size_fact", "weekend_fact"} & set(slots)
    sent = json.dumps(payload, ensure_ascii=False)
    f = center.facts
    assert not [
        v for v in (f"{f.total:.0f}", f"{f.total:.1f}", f"{f.mean:.0f}", f"{f.mean:.1f}") if v in sent
    ]


def test_센터_데이터_여러_지역도_지역별_값이_AI에_가지_않는다():
    two_center = _center(["애월읍", "한림읍"], "where")
    payload = _payload(two_center, "where")
    assert gate_llm(payload).passed
    for row in payload["status"]["by_region"]:
        assert set(row["facts"]) <= {"period", "peak_month", "low_month", "weekend"}
    slots = ex.slots(payload)
    assert not [k for k in slots if k.startswith("size_fact")]
    sent = json.dumps(payload, ensure_ascii=False)
    for f in two_center.region_facts:
        assert f"{f.total:.0f}" not in sent and f"{f.mean:.0f}" not in sent


def test_평균만_말하는_지표는_합계_없는_덩어리다():
    a = analyze(*_planned({**HUB, "metric_id": "pop_resident", "focus": "size",
                           "targets": _targets(["한림읍"], "2026-01-01", "2026-06-30")}), R)  # fmt: skip
    text, nums = ex.slots(_payload(a, "size"))["size_fact"]
    assert text == f"조회 기간의 하루 평균은 {fmt_level(a.facts.mean)} 수준이었" and len(nums) == 1


def test_여러_지역은_지역마다의_덩어리와_지역_비교_덩어리가_있다(two):
    slots = ex.slots(_payload(two, "where"))
    a, h = two.region_facts
    want = f"애월읍은 {month_label(a.peak.month)}이 가장 많았고 {month_label(a.low.month)}이 가장 적었"
    assert slots["peak_fact_a"][0] == want
    assert slots["size_fact_b"][0] == (
        f"한림읍의 조회 기간 합계는 {fmt_level(h.total)} 수준, 하루 평균은 {fmt_level(h.mean)} 수준이었"
    )
    # 어느 지역이 더 큰지: 조회 기간 합계 순위로 가림 (애월읍 1위, 한림읍 9위)
    assert slots["top_fact"] == ("애월읍이 한림읍보다 많았", [])
    # 더한 값의 달·합계는 빈칸으로 주지 않음: 어느 지역의 것인지 헷갈려 틀린 말이 됨
    assert not {"peak_fact", "size_fact", "weekend_fact"} & set(slots)


def test_지역이_셋_이상이면_가장_큰_곳과_가장_작은_곳을_말한다():
    three = _hub(["한림읍", "애월읍", "구좌읍"], "where")
    by_rank = sorted(three.regions, key=lambda r: r.status.rank.value)
    want = f"{by_rank[0].emd_nm}이 가장 많았고 {by_rank[-1].emd_nm}이 가장 적었"
    assert ex.slots(_payload(three, "where"))["top_fact"] == (want, [])


def test_지역이_하나이거나_순위가_없으면_지역_비교_덩어리가_없다(one):
    assert "top_fact" not in ex.slots(_payload(one, "trend"))
    chuja = _hub(["추자면", "한림읍"], "where")  # 추자면은 빈 날이 있어 순위가 없음
    assert "top_fact" not in ex.slots(_payload(chuja, "where"))


@pytest.mark.parametrize(
    "text",
    [
        "방문객은 {peak_fact}습니다.",
        "월별로 보면 {peak_fact}고, 주말과 평일을 비교하면 {weekend_fact}습니다.",
        "{size_fact}으며 전년 같은 기간보다 {growth} {growth_direction}습니다.",
        "{peak_fact}지만 이것만으로 원인을 말할 수는 없습니다.",
        "{weekend_fact}는데 공휴일은 따로 가리지 않았습니다.",
    ],
)
def test_덩어리_뒤에_문장을_맺거나_잇는_말을_붙이면_통과한다(one, text):
    assert _problems(one, "when", text) == []


@pytest.mark.parametrize(
    "text, why",
    [
        ("{peak_fact}다고 보기 어렵습니다.", "바로 뒤에는"),  # 부정
        ("{peak_fact}던 것은 아닙니다.", "바로 뒤에는"),
        ("{peak_fact}을 것으로 보입니다.", "바로 뒤에는"),  # 추측
        ("{growth_direction}다고 보기 어렵습니다.", "바로 뒤에는"),
        (
            "변화율은 {growth_direction}는 방향으로 {growth} 수준입니다.",
            "바로 뒤에는",
        ),  # 실제 AI 글에 나온 꼴
        ("예년보다 {growth_direction}은 편이었습니다.", "바로 뒤에는"),
        ("2026년 8월이 가장 많았습니다.", "방향 표현"),  # 달 이름을 직접 쓰면 확인할 수 없음
        ("여름에 가장 많았습니다.", "방향 표현"),
        ("가장 많은 달은 {peak_month}입니다.", "쓸 수 없는 빈칸"),  # 낱개 빈칸은 없음
        ("합계는 {total}입니다.", "쓸 수 없는 빈칸"),
    ],
)
def test_덩어리를_뒤집거나_낱개로_조립한_문장은_버린다(one, text, why):
    assert any(why in p for p in _problems(one, "when", text)), _problems(one, "when", text)


def test_지역_비교는_덩어리로만_말할_수_있다(two):
    """AI가 «애월읍이 한림읍보다 많았습니다»를 이름으로 직접 써서 문장이 버려졌음 (2026-11-17 실제 AI)."""
    assert (
        _problems(
            two,
            "where",
            "조회 기간 합계로 보면 {top_fact}습니다. {region_a}은 {rank_a}, {region_b}은 {rank_b}입니다.",
        )
        == []
    )
    assert _problems(two, "where", "{peak_fact_a}습니다. {peak_fact_b}습니다.") == []
    assert any("방향 표현" in p for p in _problems(two, "where", "애월읍이 한림읍보다 많았습니다."))
    assert any("바로 뒤에는" in p for p in _problems(two, "where", "{top_fact}다고 보기 어렵습니다."))
    twice = _problems(two, "where", "{region_a}은 {peak_fact_a}습니다.")  # «애월읍은 애월읍은 …»
    assert any("같은 지역 이름을 이어서 두 번" in p for p in twice)
    assert any("쓸 수 없는 빈칸" in p for p in _problems(two, "where", "{top_region}이 가장 많았습니다."))


def test_순위_빈칸_앞에_겹쳐_쓴_곳_수는_지운다(one):
    """«41곳 가운데 {rank}»: 빈칸이 «41곳 가운데 10위»로 채워져 «빈칸 밖의 숫자»로 버려지던 것 (실제 AI)."""
    payload = _payload(one, "trend")
    allowed = ex.slots(payload)
    of = one.status.rank.of
    assert ex.tidy(f"{of}곳 가운데 {{rank}}입니다.", allowed) == "{rank}입니다."
    assert ex.tidy(f"읍면동 {of}곳 가운데 합계 순위는 {{rank}}입니다.", allowed) == "{rank}입니다."
    # 끝이 열린 빈칸으로 문장을 끝내면 «습니다»를 붙여 맺음 (뜻이 바뀌지 않는 손질)
    assert ex.tidy("비교하면 {weekend_fact}. 규모는 {size_fact}", allowed) == (
        "비교하면 {weekend_fact}습니다. 규모는 {size_fact}습니다"
    )
    assert (
        ex.tidy("{peak_fact}고 {growth_direction}습니다.", allowed)
        == "{peak_fact}고 {growth_direction}습니다."
    )
    wrong = f"{of + 1}곳 가운데 {{rank}}입니다."  # 곳 수가 다르면 그대로 두어 검사에 걸리게
    assert ex.tidy(wrong, allowed) == wrong
    assert any("빈칸 밖의 숫자" in p for p in ex.raw_problems(wrong, payload, payload["question"], allowed))


def test_빈칸_이름표에_견주다가_없다():
    assert not [
        k for k, v in {**ex.SLOT_MEANING, **ex.SLOT_MEANING_SUM}.items() if "견주" in v or "견준" in v
    ]


def test_초점_목록이_다섯_곳에서_같다():
    """스키마·폼·AI 도구·화면 문구·AI에 알리는 말이 따로 적혀 있어, 하나만 고치면 어긋남."""
    from typing import get_args

    from oreum.plan.form import FOCUSES
    from oreum.schema.common import Focus

    want = set(get_args(Focus))
    assert set(FOCUSES) == set(PLAN_SCHEMA["properties"]["focus"]["enum"]) == want
    assert set(msg.FOCUS_NAME) == set(msg.FOCUS_TEXT) == set(msg.FOCUS_TEXT_DOC) == set(ex.FOCUS_NOTE) == want
    assert set(ex.FOCUS_SLOT) == set(ex.FOCUS_EXAMPLE) == want - {"trend"}


class FakeExplain:
    def __init__(self, answer, detail):
        text = json.dumps({"answer": answer, "detail": detail}, ensure_ascii=False)
        self.reply = NS(content=[NS(type="text", text=text)], stop_reason="end_turn",
                        usage=NS(input_tokens=50, output_tokens=30))  # fmt: skip
        self.requests, self.messages = [], self

    def create(self, **kw):
        self.requests.append(kw)
        return self.reply


def test_AI가_초점에_맞춰_쓴_문장이_빈칸으로_채워져_보고서에_들어간다(one, tmp_path):
    a = _with(one, "when")
    of = one.status.rank.of
    client = FakeExplain(
        "한림읍 방문객은 {peak_fact}습니다.",
        "{size_fact}습니다. 전년 같은 기간보다 {growth} {growth_direction}고, "
        f"{of}곳 가운데 {{rank}}입니다. 주말과 평일을 비교하면 {{weekend_fact}}습니다.",
    )
    res, _ = finish(a, R, runs_dir=tmp_path, run_id="ai", client=client, ai_steps=["질문 읽기", "시험"])
    f = a.facts
    assert res.explanation.source == "llm"
    peak, low = month_label(f.peak.month), month_label(f.low.month)
    assert res.explanation.answer == f"한림읍 방문객은 {peak}이 가장 많았고 {low}이 가장 적었습니다."
    assert f"{of}곳 가운데 {one.status.rank.value}위입니다." in res.explanation.detail
    assert f"{of}곳 가운데 {of}곳" not in res.explanation.detail  # 겹친 곳 수는 지움
    assert {n.kind for n in res.explanation.numbers} >= {"level", "growth", "rank"}
    sent = client.requests[0]["messages"][0]["content"]
    sent = sent if isinstance(sent, str) else json.dumps(sent, ensure_ascii=False)
    assert "보고서 초점: when" in sent and "answer는 {peak_fact}를 넣어" in sent
    text = _docx_text(tmp_path / "ai/report.docx")
    assert f"하루 평균은 {fmt_level(f.mean)} 수준이었습니다." in text
    assert msg.AI_WORK_DOC.format(steps="질문 읽기 → 시험") in text
    # AI가 이미 쓴 값(가장 많은 달·합계·주말)의 규칙 문장은 다시 붙이지 않음 (2026-11-18: 두 번 나왔음)
    assert res.explanation.slots_used >= {"peak_fact", "size_fact", "weekend_fact"}
    assert (
        text.count("조회 기간 합계는") == 1
        and "하루 평균으로 보면" not in text
        and "주말 하루 평균(" not in text
    )


def test_AI가_쓰지_않은_값의_규칙_문장은_AI_문장_뒤에_붙는다(one, tmp_path):
    """AI가 전년 대비만 말하면 합계·가장 많은 달·주말은 규칙 문장으로 (값이 보고서에서 빠지지 않게).
    하나만 썼으면 그것만 뺌."""
    only_growth = FakeExplain("전년 같은 기간보다 {growth} {growth_direction}습니다.", "{rank}입니다.")
    finish(one, R, runs_dir=tmp_path, run_id="g", client=only_growth)
    text = _docx_text(tmp_path / "g/report.docx")
    assert "조회 기간 합계는" in text and "하루 평균으로 보면" in text and "주말 하루 평균(" in text
    with_size = FakeExplain("전년 같은 기간보다 {growth} {growth_direction}습니다.", "{size_fact}습니다.")
    finish(one, R, runs_dir=tmp_path, run_id="s", client=with_size)
    text = _docx_text(tmp_path / "s/report.docx")
    assert text.count("조회 기간 합계는") == 1 and "하루 평균으로 보면" in text and "주말 하루 평균(" in text


def test_지역이_여럿이면_AI가_지역마다_쓴_가장_많은_달은_다시_붙이지_않는다(two, tmp_path):
    ai = FakeExplain(
        "조회 기간 합계로 보면 {top_fact}습니다.",
        "{region_a}은 {rank_a}, {region_b}은 {rank_b}입니다. {peak_fact_a}습니다. {peak_fact_b}습니다.",
    )
    res, _ = finish(_with(two, "where"), R, runs_dir=tmp_path, run_id="p", client=ai)
    assert res.explanation.source == "llm"
    text = _docx_text(tmp_path / "p/report.docx")
    assert "가장 많은 달은 애월읍" not in text and "주말 하루 평균을 평일 하루 평균으로 나누면" in text


def test_초점의_답이_든_빈칸이_없으면_AI에게_그렇다고_알린다(center, tmp_path):
    client = FakeExplain("전년 같은 기간보다 {growth} {growth_direction}습니다.", "")
    finish(_with(center, "size"), R, runs_dir=tmp_path, run_id="c", client=client)
    sent = client.requests[0]["messages"][0]["content"]
    sent = sent if isinstance(sent, str) else json.dumps(sent, ensure_ascii=False)
    assert "이 초점의 답이 든 빈칸이 목록에 없으니" in sent and "{size_fact}" not in sent


def test_AI_없이_만든_보고서에는_AI가_한_일_줄이_없다(one, tmp_path):
    finish(_with(one, "when"), R, runs_dir=tmp_path, run_id="no")
    assert "AI가 한 일" not in _docx_text(tmp_path / "no/report.docx")


# ---------------------------------------------------------------- 화면


def _screen(step, a, **state):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "main.py"))
    at.session_state["step"] = step
    at.session_state["draft"], at.session_state["check"] = a.plan, a.check
    if step == "result":
        at.session_state["analysis"] = a
    for k, v in state.items():
        at.session_state[k] = v
    at.run(timeout=120)
    assert not at.exception
    return at


def test_계획_확인에서_현황_계획의_초점을_바꿀_수_있다(one):
    at = _screen("review", one)
    box = at.selectbox(key="focus_pick")
    assert box.value == "trend" and box.options == [msg.FOCUS_TEXT[f] for f in ("trend", "when", "size")]
    box.set_value("when").run(timeout=60)
    assert not at.exception and at.session_state.draft.focus == "when"
    assert at.session_state.check == one.check  # 초점은 계획 점검을 바꾸지 않음


def test_지역이_여럿이면_지역_비교_초점도_고를_수_있고_효과_판정에는_칸이_없다(two):
    at = _screen("review", two)
    assert msg.FOCUS_TEXT["where"] in at.selectbox(key="focus_pick").options
    form = {
        **HUB,
        "kind": "single",
        "rain_use": True,
        "targets": _targets(["대정읍"], "2024-11-28", "2024-12-01"),
    }
    d, c = _planned(form)
    effect = _screen("review", NS(plan=d, check=c))
    assert "focus_pick" not in [s.key for s in effect.selectbox]


def test_결과_화면에_초점_줄이_나오고_재방문_코드에_담기지_않음을_알린다(one):
    at = _screen("result", _with(one, "when"))
    glance = next(m.value for m in at.markdown if msg.GLANCE_TITLE in m.value)
    assert msg.GLANCE_FOCUS in glance and "가장 많은 달" in glance
    notes = " ".join(c.value for c in at.caption)
    assert msg.REVISIT_FOCUS.format(name="시기") in notes
    assert msg.AI_WORK not in " ".join(m.value for m in at.markdown)  # 폼·코드로 세운 계획: AI 표시 없음


def _loop(draft, log):
    return NS(
        status="submitted",
        draft=draft,
        log=log,
        revisions=[],
        tool_calls=3,
        llm_calls=[],
        ask=None,
        moved=None,
    )


def test_AI가_세운_계획이면_확인_화면과_결과_화면에_AI_표시가_나온다(one):
    a = _with(one, "when")
    log = [
        "질문: 언제",
        "명세 검색: «방문객» → 후보 2개",
        "계획 점검: 통과",
        "보고서 초점: 시기",
        "계획 제출: 통과",
    ]
    said = {"said": ["한림읍 언제 제일 붐비나"], "asked": ["어느 해를 볼까요?"]}
    review = _screen("review", a, loop=_loop(a.plan, log), **said)
    marks = " ".join(m.value for m in review.markdown)
    assert marks.count(msg.AI_CHIP) == 4  # 방법·무엇을·어디서·언제
    assert msg.REVIEW_FOCUS_BY_AI.format(name="시기") in " ".join(c.value for c in review.caption)
    result = _screen("result", a, loop=_loop(a.plan, log), **said)
    marks = " ".join(m.value for m in result.markdown)
    line = msg.AI_WORK_SEP.join(
        [msg.AI_WORK_READ, msg.AI_WORK_SEARCH.format(n=1), msg.AI_WORK_ASK.format(n=1),
         msg.AI_WORK_CHECK.format(n=2), msg.AI_WORK_FOCUS.format(name="시기")]
    )  # fmt: skip
    assert msg.AI_WORK in marks and line in marks.replace("&gt;", ">").replace("&#x27;", "'")
    assert msg.AI_WORK_NOTE in " ".join(c.value for c in result.caption)


def test_사용자가_초점을_바꾸면_AI가_골랐다고_하지_않는다(one):
    a = _with(one, "size")  # AI는 시기를 골랐는데 사용자가 규모로 바꿈
    ai = one.plan.model_copy(update={"focus": "when"})
    log = ["명세 검색: «방문객» → 후보 2개", "계획 제출: 통과"]
    review = _screen("review", a, loop=_loop(ai, log), said=["q"], asked=[])
    assert "골랐어요" not in " ".join(c.value for c in review.caption)  # «시기»도 «규모»도 아님
    result = _screen("result", a, loop=_loop(ai, log), said=["q"], asked=[])
    marks = " ".join(m.value for m in result.markdown)
    assert msg.AI_WORK in marks and "초점 «" not in marks  # 계획은 AI가 세웠지만 초점은 사용자가 고름


# ---------------------------------------------------------------- 검토에서 나온 경우 (2026-11-17)


def test_여러_지역의_규모_초점은_지역마다의_합계가_첫머리이고_지역_비교_표가_앞에_온다(two):
    a, h = two.region_facts
    result = dict((label, text) for label, text, _ in _glance(two, "size"))[msg.GLANCE_RESULT]
    assert result.startswith(f"기간 합계: 애월읍 {fmt_level(a.total)}, 한림읍 {fmt_level(h.total)} / 애월읍")
    keys = ["fig_index", "fig_level", "tbl_yoy", "tbl_regions", "tbl_month", "tbl_dow"]
    pngs = {k: k.encode() for k in keys}
    order = [
        v.decode()
        for kind, v in report_blocks(_inp(two, "size"), ["본문"], pngs, [], "출처")
        if kind == "img"
    ]
    assert order[:3] == ["fig_index", "tbl_regions", "fig_level"]


def test_초점의_답은_있는데_전년_대비와_순위가_없으면_까닭이_있는_곳을_가리킨다():
    """추자면은 빈 날이 있어 전년 대비·순위가 없음. 전에는 초점의 답만 나오고 «까닭은 한계에»가 사라졌음."""
    chuja = _hub(["추자면"], "when")
    assert chuja.status.total_growth_pct is None and chuja.status.rank is None and chuja.facts.peak
    rows = glance_lines(
        target=target_line(chuja.plan), kind="status", status=chuja.status, focus="when", facts=chuja.facts,
        unit="명", grade="O", limits=True,
    )  # fmt: skip
    result = dict((label, text) for label, text, _ in rows)[msg.GLANCE_RESULT]
    assert (
        result.startswith("가장 많은 달 ")
        and "전년 대비와 순위는 내지 못했어요" in result
        and "한계" in result
    )


def test_같은_계획이_초점만_다르게_불려_오면_그_계획의_초점을_따른다(one):
    """지난 실행을 다시 열 때: 앞에서 칸으로 고른 초점이 불러온 계획의 초점을 덮어썼음."""
    at = _screen("review", one)
    at.selectbox(key="focus_pick").set_value("size").run(timeout=60)
    assert at.session_state.draft.focus == "size"
    at.session_state["draft"] = one.plan.model_copy(update={"focus": "when"})  # 같은 계획, 초점만 다름
    at.run(timeout=60)
    assert at.session_state.draft.focus == "when" and at.selectbox(key="focus_pick").value == "when"


def test_계획_고치기로_폼에_갔다_오면_AI_표시는_두_화면_모두에서_사라지고_초점은_남는다(one):
    """전에는 확인 화면에만 «AI가 정함»이 남고 결과 화면의 «AI가 한 일»은 없었음."""
    a = _with(one, "when")
    log = ["명세 검색: «방문객» → 후보 2개", "계획 제출: 통과"]
    at = _screen("review", a, loop=_loop(a.plan, log), said=["q"], asked=[], question="한림읍 언제 붐비나")
    assert " ".join(m.value for m in at.markdown).count(msg.AI_CHIP) == 4
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=60)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=60)  # 폼을 그대로 다시 냄
    assert at.session_state.step == "review" and at.session_state.draft.focus == "when"
    assert msg.AI_CHIP not in " ".join(m.value for m in at.markdown)
    assert "keep_focus" not in at.session_state  # 낸 뒤에는 지움


# ---------------------------------------------------------------- 지역이 여럿이면 한 지역만 골라 쓰지 않음


def test_지역별_빈칸을_일부_지역만_쓴_문장은_다시_쓰게_한다(two):
    """2026-11-18 실제 AI: 네 곳을 물었는데 «{peak_fact_a}습니다. {size_fact_a}습니다.»처럼 첫 지역만
    자세히 쓰고 나머지 지역의 전년 대비는 본문에 없었음 (세 번 가운데 세 번)."""
    some = _problems(two, "where", "{peak_fact_a}습니다. {size_fact_a}습니다.")
    assert sum("일부 지역만" in p for p in some) == 1
    assert "{peak_fact_b}" in "".join(some) and "{size_fact_b}" in "".join(some)
    part = _problems(two, "where", "{region_a}은 전년 같은 기간보다 {growth_a} {growth_direction_a}습니다.")
    assert any("일부 지역만" in p and "{growth_b}" in p for p in part)
    full = (
        "{region_a}은 {rank_a}, {region_b}은 {rank_b}입니다. {region_a}은 전년 같은 기간보다 {growth_a} "
        "{growth_direction_a}고, {region_b}은 {growth_b} {growth_direction_b}습니다. "
        "{peak_fact_a}습니다. {peak_fact_b}습니다."
    )
    assert _problems(two, "where", full) == []
    # 지역 이름만 쓰거나 지역별 빈칸을 아예 안 쓰는 것은 괜찮음 (그 내용은 표와 규칙 문장에 있음)
    assert _problems(two, "where", "조회 기간 합계로 보면 {top_fact}습니다.") == []


def test_순위가_없는_지역은_빠져도_일부만_쓴_것이_아니다():
    chuja = _hub(["추자면", "한림읍"], "trend")  # 추자면은 빈 날이 있어 순위 빈칸이 없음
    assert "rank_a" not in ex.slots(_payload(chuja, "trend"))
    assert _problems(chuja, "trend", "{region_b}은 {rank_b}입니다.") == []


def test_지역별_증감_빈칸은_그_지역_이름과_같은_문장에_쓴다(two):
    """2026-11-18 실제 AI: «{growth_direction_a}고 전년 같은 기간과 비교해 {growth_a} 달라졌습니다.» →
    «줄었고 전년 같은 기간과 비교해 0.8% 달라졌습니다.» (어느 지역인지 없음)"""
    bad = (
        "{growth_direction_a}고 전년 같은 기간과 비교해 {growth_a} 달라졌습니다. "
        "{region_b}은 {growth_b} {growth_direction_b}습니다."
    )
    assert any("어느 지역" in p and "{region_a}" in p for p in _problems(two, "where", bad))
    late = (
        "전년보다 {growth_a} {growth_direction_a}고 {region_a}입니다. "
        "{region_b}은 {growth_b} {growth_direction_b}습니다."
    )
    assert any("어느 지역" in p for p in _problems(two, "where", late))  # 이름이 뒤에 오면 주어가 아님
    named = "애월읍은 {growth_a} {growth_direction_a}고, 한림읍은 {growth_b} {growth_direction_b}습니다."
    assert _problems(two, "where", named) == []  # 질문에 있던 이름을 직접 써도 됨


def test_지역이_하나인_현황은_지역별_검사와_상관없다(one):
    assert (
        _problems(one, "trend", "전년 같은 기간보다 {growth} {growth_direction}습니다. {rank}입니다.") == []
    )


# ---------------------------------------------------------------- 지역이 여럿일 때 본문도 초점을 따름


@pytest.fixture(scope="module")
def four():
    return _hub(["애월읍", "한림읍", "성산읍", "대정읍"], "trend")


def _body(a, focus) -> list[str]:
    """AI 없이 쓴 «분석 결과» 본문 (틀 문장 + 규칙 문장), 보고서에 나오는 순서대로."""
    inp = _inp(a, focus)
    return [t for t, _ in [*template_texts(inp), *rest_facts(inp)]]


def test_여러_지역의_규모_초점은_본문도_지역마다의_합계로_시작한다(two):
    """2026-11-18: 요약과 표 순서는 초점을 따르는데 본문은 추세와 같은 순서(전년 대비부터)였고,
    지역마다의 합계는 본문 문장에 아예 없었음."""
    a, h = two.region_facts
    text, nums = lead_fact(_inp(two, "size"))
    assert text.startswith(
        f"조회 기간 합계는 애월읍 {fmt_level(a.total)}, 한림읍 {fmt_level(h.total)}입니다."
    )
    assert text.endswith(msg.FACT_NOT_PEOPLE_DOC)  # 유동인구: 사람 수가 아님을 그 자리에서
    assert [(n.value, n.kind) for n in nums] == [(a.total, "level"), (h.total, "level")]
    body = _body(two, "size")
    assert body[0] == text and body.count(text) == 1
    assert body[1:] == _body(two, "trend")  # 나머지는 추세와 같은 문장, 같은 순서


def test_여러_지역의_지역_비교_초점은_본문이_어디가_많았는지로_시작한다(two, four):
    assert lead_fact(_inp(two, "where")) == ("조회 기간 합계로 보면 애월읍이 한림읍보다 많았습니다.", [])
    text, nums = lead_fact(_inp(four, "where"))
    assert text == "조회 기간 합계로 보면 애월읍이 가장 많았고 대정읍이 가장 적었습니다." and nums == []
    body = _body(four, "where")
    assert body[0] == text and body[1:] == _body(four, "trend")


def test_추세와_시기_초점의_여러_지역_본문은_그대로다(two):
    assert lead_fact(_inp(two, "trend")) is None
    when = _body(two, "when")
    assert when[0].startswith("가장 많은 달은 애월읍") and sorted(when) == sorted(_body(two, "trend"))


def test_센터_데이터_여러_지역의_규모_초점은_본문에_합계를_쓰지_않는다():
    a = _center(["애월읍", "한림읍"], "size")
    assert lead_fact(_inp(a, "size")) is None
    assert _body(a, "size") == _body(a, "trend")


def test_규모_초점의_지역별_합계가_Word_본문_첫_문장이고_반출_점검을_통과한다(four, tmp_path):
    rr, _ = finish(_with(four, "size"), R, runs_dir=tmp_path, run_id="s")
    assert rr.gate.passed
    text = _docx_text(tmp_path / "s" / "report.docx")
    lead = lead_fact(_inp(four, "size"))[0]
    assert text.index(lead) < text.index("애월읍은 전년 같은 기간보다")


def test_지역별_빈칸_안내는_지역이_여럿일_때만_AI에_보낸다(one, two, tmp_path):
    """2026-11-18: 안내를 설명 프롬프트에 늘 넣었더니(explain.v4) 지역이 하나인 현황에서 AI가 없는 빈칸
    {growth_direction_a}를 쓰는 등, 처음 쓴 문장이 통과하는 비율이 6/6에서 2/10로 떨어졌음."""
    from oreum.llm import load_prompt

    assert "{growth_direction_a}" not in load_prompt(R.llm.explain_prompt)  # 본문에는 그 안내가 없음
    note = load_prompt(ex.REGION_PROMPT).strip()
    assert "{growth_direction_a}" in note

    def sent(a, run):
        client = FakeExplain("전년 같은 기간보다 {growth} {growth_direction}습니다.", "")
        finish(a, R, runs_dir=tmp_path, run_id=run, client=client)
        content = client.requests[0]["messages"][0]["content"]
        return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)

    assert note.splitlines()[0] not in sent(one, "one")
    assert note.splitlines()[0] in sent(two, "two")
