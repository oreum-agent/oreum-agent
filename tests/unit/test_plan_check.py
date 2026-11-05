"""plan_check — 골든 계획 문항의 폼 경로와 규칙별 세부."""

import json
from datetime import date

import pytest

from oreum.config import ROOT
from oreum.data import refs
from oreum.plan.check import plan_check
from oreum.rules import default_rules
from oreum.schema.plan import PlanDraft

R = default_rules()
TODAY = date(2026, 11, 4)
FULL_HUB = (
    date(2019, 1, 1),
    date(2026, 7, 31),
)  # 허브를 다 받았다고 가정 (내장 데이터가 늘어도 시험이 흔들리지 않게)
CASES = [json.loads(line) for line in (ROOT / "tests" / "golden" / "plan_cases.jsonl").open(encoding="utf-8")]
FORM_CASES = [c for c in CASES if c["form"]]


def draft(form: dict, question: str = "시험") -> PlanDraft:
    targets = [{"emd_cd": refs.emd_code(n), "emd_nm": n, "start": s, "end": e} for n, s, e in form["targets"]]
    if "fetch_range" in form:
        fr = form["fetch_range"]
    else:
        fr = [min(t["start"] for t in targets), max(t["end"] for t in targets)]
    rest = {k: v for k, v in form.items() if k not in ("targets", "fetch_range")}
    return PlanDraft.model_validate(
        {"question": question, **rest, "targets": targets, "fetch_range": {"start": fr[0], "end": fr[1]}}
    )


def check(form: dict, **kw):
    return plan_check(draft(form), R, today=TODAY, hub_coverage=kw.pop("hub_coverage", FULL_HUB), **kw)


def test_골든_계획_문항은_31개():
    assert [c["id"] for c in CASES] == [f"P-{i:02d}" for i in range(1, 32)]  # P-31 업종 거르기 (2026-11-04)
    assert len(FORM_CASES) == 24  # 나머지 7개(P-21~25, 29, 30)는 되묻기·안내라 LLM 경로에서만 시험


@pytest.mark.golden_fast
@pytest.mark.parametrize("case", FORM_CASES, ids=[c["id"] for c in FORM_CASES])
def test_골든_폼_경로(case):
    res = check(case["form"])
    exp = case["expect"]
    codes = [p.code for p in res.problems]
    assert sorted(codes) == sorted(exp["codes"]), codes
    assert res.ok == exp["ok"]
    assert res.expected.route == exp["route"] and res.expected.cap == exp["cap"]
    if "suggest" in exp:
        assert any(exp["suggest"] in p.suggest for p in res.problems)
    if "manual" in exp:
        assert res.files.manual == exp["manual"]


def test_방어축제_받을_기간은_사건_전_12개월부터():
    res = check(FORM_CASES[0]["form"])
    assert (res.fetch_range.start, res.fetch_range.end) == (date(2023, 11, 1), date(2024, 12, 31))
    assert res.files.auto == 1 and res.files.manual == 0 and res.hub_calls_needed == 0


def test_내장_데이터_밖은_허브_호출_수를_세고_한도를_넘으면_알린다():
    form = FORM_CASES[0]["form"]
    short = (date(2024, 8, 19), date(2024, 12, 31))
    res = check(form, hub_coverage=short)
    gap = (date(2024, 8, 19) - date(2023, 11, 1)).days
    assert res.hub_calls_needed == gap * 7
    assert "HUB_QUOTA" in [p.code for p in res.problems] and res.ok  # 경고일 뿐


def test_센터_데이터는_읍면동을_고르지_않고_달마다_한_파일():
    """데이콘 답변(2026-11-05) 전엔 «43곳 × 13개월 = 559개 파일»로 효과 판정을 막았음."""
    res = check(next(c for c in FORM_CASES if c["id"] == "P-19")["form"])
    assert "PER_EMD_ONLY" not in [p.code for p in res.problems] and res.files.manual == 13


def test_센터_데이터가_사건_전_비교_기간을_못_채우면_막는다():
    form = {"kind": "single", "metric_id": "pop_visit", "dataset_ids": ["center:4-11"], "period": "D",
            "targets": [["대정읍", "2025-11-20", "2025-11-23"]]}  # fmt: skip
    codes = [p.code for p in check(form).problems]
    assert "DATE_OUT_OF_RANGE" in codes  # 4-11은 2025-05부터, 12개월 전(2024-11)부터 필요


@pytest.mark.parametrize(
    ("dataset_id", "suggest"),
    [("center:1-01", []), ("center:1-07", ["center:1-08"])],  # 2018-12까지 / 2025-06까지(v01 → v02 제안)
)
def test_끝난_데이터는_그_뒤_기간을_막는다(dataset_id, suggest):
    form = {"kind": "islandwide", "metric_id": "card_amt", "dataset_ids": [dataset_id], "period": "M",
            "targets": [], "fetch_range": ["2026-06-01", "2026-06-30"]}  # fmt: skip
    res = check(form)
    p = next(p for p in res.problems if p.code == "DATE_OUT_OF_RANGE")
    assert not res.ok and p.suggest == suggest and "밖입니다" in p.detail
    assert res.hub_calls_needed == 0


def test_없는_데이터와_맞지_않는_지역():
    bad = draft(FORM_CASES[0]["form"]).model_copy(update={"dataset_ids": ["hub:999"]})
    res = plan_check(bad, R, today=TODAY, hub_coverage=FULL_HUB)
    assert not res.ok and "UNKNOWN_DATASET" in [p.code for p in res.problems]
    d = draft(FORM_CASES[0]["form"])
    wrong = d.model_copy(update={"targets": [d.targets[0].model_copy(update={"emd_nm": "애월읍"})]})
    assert "UNKNOWN_EMD" in [
        p.code for p in plan_check(wrong, R, today=TODAY, hub_coverage=FULL_HUB).problems
    ]


def test_월_단위_사건_길이_상한():
    form = {"kind": "single", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
            "targets": [["애월읍", "2024-01-01", "2025-06-30"]]}  # fmt: skip
    assert "EVENT_TOO_LONG" in [p.code for p in check(form).problems]


def test_센터_날씨를_쓰면_달마다_파일이_하나씩_늘어난다():
    form = {**FORM_CASES[0]["form"], "rain": {"use": True, "source": "center_5_02"}}
    res = check(form)
    assert res.files.manual == 14 and "RAIN_MISSING" not in [p.code for p in res.problems]


def test_거르기는_센터_데이터의_범주_칸만():
    pos = {"kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
           "targets": [["애월읍", "2026-01-01", "2026-06-30"]]}  # fmt: skip
    ok = check({**pos, "filters": [{"column": "biz_mid_nm", "contains": "한식"}]})
    assert "FILTER_COLUMN" not in [p.code for p in ok.problems]
    bad = check({**pos, "filters": [{"column": "sale_amt", "contains": "1"}]})
    p = next(p for p in bad.problems if p.code == "FILTER_COLUMN")
    assert not bad.ok and "중분류업종명" in p.detail
    hub = check({**FORM_CASES[0]["form"], "filters": [{"column": "biz_mid_nm", "contains": "한식"}]})
    detail = next(p.detail for p in hub.problems if p.code == "FILTER_COLUMN")
    assert "허브 데이터는 거를 칸이 없습니다" in detail


def test_강수를_쓰면_내장_강수_기간을_본다():
    form = {**FORM_CASES[0]["form"], "rain": {"use": True, "source": "kma_asos"}}
    ok = check(form, rain_coverage=(date(2019, 1, 1), date(2026, 11, 3)))
    assert "RAIN_MISSING" not in [p.code for p in ok.problems] and ok.expected.cap == "strong"
    # 기준 기간(사건 전 56일)을 못 덮음
    short = check(form, rain_coverage=(date(2024, 11, 1), date(2026, 11, 3)))
    p = next(p for p in short.problems if p.code == "RAIN_MISSING")
    assert "2024-11-01" in p.detail and short.expected.cap == "weak"


def test_지역을_견줄_수_없는_데이터는_계획_확인에서_막는다():
    """버스 이용자(허브 613)·격자 데이터는 분석 실행에서야 오류가 났음 (2026-11-05 화면 점검 A1)."""
    from oreum.plan.check import analyzable
    from oreum.spec import get_spec

    assert analyzable(get_spec("hub:583")) and analyzable(get_spec("center:1-19"))
    assert not analyzable(get_spec("hub:613")) and not analyzable(get_spec("center:1-10"))
    form = {"kind": "single", "metric_id": "bus_users", "dataset_ids": ["hub:613"], "period": "D",
            "targets": [["대정읍", "2024-11-28", "2024-12-01"]]}  # fmt: skip
    res = check(form)
    assert not res.ok and "NOT_REGIONAL" in [p.code for p in res.problems]


@pytest.mark.parametrize(
    ("kind", "regions", "starts", "want"),
    [
        ("single", ["대정읍", "안덕면"], None, "1곳만"),
        ("multi", ["대정읍"], None, "2곳 이상"),
        ("multi", ["대정읍", "안덕면"], ["2024-11-28", "2024-11-29"], "모두 같아야"),
        ("staggered", ["대정읍", "안덕면"], None, "다르게 적어"),
        ("status", ["대정읍", "안덕면", "애월읍", "한림읍", "한경면"], None, "4곳까지"),
    ],
)
def test_분석_종류와_지역이_안_맞으면_한국어로_알린다(kind, regions, starts, want):
    """예전엔 «single은 대상 지역이 1곳이어야» 같은 내부 이름이 화면에 나왔음 (A2)."""
    from oreum.plan.form import FormError, draft_from_form

    starts = starts or ["2024-11-28"] * len(regions)
    targets = [{"emd_nm": r, "start": s, "end": "2024-12-01"} for r, s in zip(regions, starts, strict=True)]
    form = {"kind": kind, "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D"}
    form["targets"] = targets
    with pytest.raises(FormError, match=want) as e:
        draft_from_form(form, "q")
    assert kind not in str(e.value)
