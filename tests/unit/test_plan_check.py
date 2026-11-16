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


def test_골든_계획_문항은_33개():
    # P-31 업종 거르기 (2026-11-04), P-32·33 중국인 방문인구 (2026-11-16)
    assert [c["id"] for c in CASES] == [f"P-{i:02d}" for i in range(1, 34)]
    assert len(FORM_CASES) == 25  # 나머지 8개(P-21~25, 29, 30, 33)는 되묻기·안내라 LLM 경로에서만


# 포스 2026년 상반기를 묻는 골든 문항. 포스 계열의 끝 달(2025-10)을 명세에 넣으면서(2026-11-17) 이 기간은
# «자료 기간 밖»이 됐습니다. 골든 사례 파일은 고치지 않았고(실제 AI 골든과 함께 정해야 함), 여기서는 같은
# 계획을 한 해 앞(2025년 상반기)으로 옮겨 같은 기대를 확인합니다. 원래 기간이 막히는 것은 아래 시험이 봅니다.
POS_ENDED = {"P-16", "P-31"}


def _year_back(form: dict) -> dict:
    return {**form, "targets": [[n, s.replace("2026", "2025"), e.replace("2026", "2025")]
                                for n, s, e in form["targets"]]}  # fmt: skip


@pytest.mark.parametrize("case_id", sorted(POS_ENDED))
def test_포스_끝_달_뒤를_묻는_골든_문항은_자료_기간_밖으로_막힌다(case_id):
    case = next(c for c in CASES if c["id"] == case_id)
    assert all(s.startswith("2026") for _, s, _ in case["form"]["targets"])  # 사례가 바뀌면 이 표도 정리
    res = check(case["form"])
    out = [p for p in res.problems if p.code == "DATE_OUT_OF_RANGE"]
    assert not res.ok and len(out) == 1
    assert out[0].detail == "외식업 포스 이용 현황(읍면동)의 자료 기간(2018-11 ~ 2025-10-31) 밖입니다"


@pytest.mark.golden_fast
@pytest.mark.parametrize("case", FORM_CASES, ids=[c["id"] for c in FORM_CASES])
def test_골든_폼_경로(case):
    res = check(_year_back(case["form"]) if case["id"] in POS_ENDED else case["form"])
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
    assert "1,000회" in next(p.detail for p in res.problems if p.code == "HUB_QUOTA")


def test_허브_한도를_늘리면_한도_경고도_그만큼_늦게(monkeypatch):
    """증량이 승인돼 설정에 적으면 계획 점검의 «한도를 넘습니다»도 그 숫자를 따름 (2026-11-10)."""
    from oreum.data import hub

    monkeypatch.setattr(hub, "QUOTA_ENV", {"pop": "Q_POP", "bus": "Q_BUS"})
    monkeypatch.setattr(hub, "read_env", lambda name: "20000" if name == "Q_POP" else None)
    res = check(FORM_CASES[0]["form"], hub_coverage=(date(2024, 8, 19), date(2024, 12, 31)))
    assert res.hub_calls_needed == 292 * 7  # 2,044회: 950회는 넘고 19,000회는 안 넘음
    assert "HUB_QUOTA" not in [p.code for p in res.problems]


def test_센터_데이터는_읍면동을_고르지_않고_달마다_한_파일():
    """데이콘 답변(2026-11-05) 전엔 «43곳 × 13개월 = 559개 파일»로 효과 판정을 막았음."""
    res = check(next(c for c in FORM_CASES if c["id"] == "P-19")["form"])
    assert "PER_EMD_ONLY" not in [p.code for p in res.problems] and res.files.manual == 13


def test_센터_데이터가_사건_전_비교_기간을_못_채우면_막는다():
    """탐나는전(1-32)은 2023-01부터, 이어지는 앞 판이 없음 → 2023년 3월 사건은 앞 12개월을 못 채움.
    (예전 예시였던 유동인구 v02 2025-11은 이제 v01과 이어 붙여 채움)"""
    form = {"kind": "single", "metric_id": "amount", "dataset_ids": ["center:1-32"], "period": "D",
            "targets": [["대정읍", "2023-03-01", "2023-03-05"]]}  # fmt: skip
    p = next(p for p in check(form).problems if p.code == "DATE_OUT_OF_RANGE")
    assert p.suggest == ["status"] and "2023-01부터" in p.detail


def test_끝난_데이터는_그_뒤_기간을_막는다():
    form = {"kind": "islandwide", "metric_id": "card_amt", "dataset_ids": ["center:1-01"], "period": "M",
            "targets": [], "fetch_range": ["2026-06-01", "2026-06-30"]}  # fmt: skip
    res = check(form)
    p = next(p for p in res.problems if p.code == "DATE_OUT_OF_RANGE")
    assert not res.ok and p.suggest == [] and "밖입니다" in p.detail  # 1-01은 2018-12까지, 이어지는 판 없음
    assert res.hub_calls_needed == 0


def test_끝난_v01을_골라도_뒤_기간은_이어지는_판으로_받는다():
    """예전엔 v01(~2025-06) 뒤 기간을 막고 v02로 바꾸라고 했음. 이제 판은 한 계열 (2026-11-09)."""
    from oreum.data.ingest import expected_months

    form = {"kind": "islandwide", "metric_id": "card_amt", "dataset_ids": ["center:1-07"], "period": "M",
            "targets": [], "fetch_range": ["2026-06-01", "2026-06-30"]}  # fmt: skip
    res = check(form)
    assert res.ok, res.problems
    need = expected_months(draft(form), res)  # 이례성은 앞 3년의 같은 달도 받음: 2025-04까지 v01, 그 뒤 v02
    assert need == {"center:1-07": ["2023-06", "2024-06"], "center:1-08": ["2025-06", "2026-06"]}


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
           "targets": [["애월읍", "2025-01-01", "2025-06-30"]]}  # fmt: skip
    ok = check({**pos, "filters": [{"column": "biz_mid_nm", "contains": "한식"}]})
    assert "FILTER_COLUMN" not in [p.code for p in ok.problems]
    bad = check({**pos, "filters": [{"column": "sale_amt", "contains": "1"}]})
    p = next(p for p in bad.problems if p.code == "FILTER_COLUMN")
    assert not bad.ok and "중분류업종명" in p.detail
    hub = check({**FORM_CASES[0]["form"], "filters": [{"column": "biz_mid_nm", "contains": "한식"}]})
    detail = next(p.detail for p in hub.problems if p.code == "FILTER_COLUMN")
    assert "허브 데이터는 거를 칸이 없습니다" in detail


# ---------------------------------------------------------------- 업종 거르기 말 (2026-11-16)
# 실제 AI가 «카페»를 중분류·소분류로, «치킨»을 중분류로 거르는 계획을 냈음. 업종 표(data/ref/pos_biz.csv)에
# «카페»가 든 이름은 «빠/카페»(유흥주점)와 «보드게임카페»뿐이라 0행이거나 엉뚱한 업종이 잡힘.
POS = {"kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
       "targets": [["애월읍", "2025-01-01", "2025-06-30"]]}  # fmt: skip


def _word(column: str, word: str, **kw):
    res = check({**POS, "filters": [{"column": column, "contains": word}]}, **kw)
    return res, [p for p in res.problems if p.code == "FILTER_WORD"]


@pytest.mark.parametrize(
    ("column", "word", "tells"),
    [
        ("biz_mid_nm", "카페", ["소분류", "«커피전문점»"]),  # 흔한 말 → 표의 이름
        ("biz_small_nm", "카페", ["«빠/카페»", "«보드게임카페»", "«커피전문점»"]),  # 엉뚱한 업종만 잡힘
        ("biz_small_nm", "커피숍", ["«커피전문점»"]),
        ("biz_mid_nm", "치킨", ["소분류", "«후라이드/양념치킨»"]),  # 다른 칸에서 잡히는 이름
        ("biz_small_nm", "빵집", ["«제과점»"]),
        ("biz_mid_nm", "없는업종", ["업종 표에 없는 말"]),
        ("biz_mid_nm", "커피전문점", ["소분류", "«커피전문점»"]),  # 소분류 이름을 중분류 칸에 넣음
    ],
)
def test_업종_표에_없는_거르기_말은_AI에게_고칠_것으로_돌려준다(column, word, tells):
    res, found = _word(column, word, filter_words="error")
    assert not res.ok and len(found) == 1 and found[0].severity == "error"
    assert "업종 표" in found[0].detail and all(t in found[0].detail for t in tells), found[0].detail


@pytest.mark.parametrize(
    ("column", "word"),
    [("biz_mid_nm", "한식"), ("biz_mid_nm", "커피"), ("biz_small_nm", "커피전문점"), ("biz_small_nm", "치킨"),
     ("biz_small_nm", "냉면"), ("biz_mid_nm", "분식")],
)  # fmt: skip
def test_업종_표에_있는_거르기_말은_그대로_통과한다(column, word):
    res, found = _word(column, word, filter_words="error")
    assert res.ok and not found


def test_폼에서_넣은_거르기_말은_막지_않고_안내만_한다():
    res, found = _word("biz_mid_nm", "카페")  # 화면(폼·확인 화면의 조건 상자)은 기본값
    assert res.ok and len(found) == 1 and found[0].severity == "warn" and "«커피전문점»" in found[0].detail


def test_업종_표가_없는_칸의_거르기_말은_보지_않는다():
    card = _card(
        "center:1-07", "2024-11-01", "2024-11-30", filters=[{"column": "biz_nm", "contains": "카페"}]
    )
    assert "FILTER_WORD" not in [p.code for p in check(card, filter_words="error").problems]


def test_흔한_업종_말_표의_이름은_모두_업종_표에_있다():
    table = refs.pos_biz()
    words = refs.biz_words()
    assert {"카페", "커피숍"} <= set(words) and words["카페"] == ("biz_small_nm", "커피전문점")
    for word, (column, name) in words.items():
        assert name in set(table[column]), (word, column, name)
        assert word not in name  # 표의 이름에 이미 든 말은 풀 필요가 없음


def test_거르기_말이_실제로_잡는_업종_이름():
    from oreum.plan.check import biz_matches

    assert biz_matches("biz_small_nm", "커피") == ["커피전문점"]
    assert biz_matches("biz_small_nm", "카페") == ["빠/카페", "보드게임카페"]
    assert biz_matches("biz_mid_nm", "카페") == [] and biz_matches("biz_nm", "카페") is None
    assert len(biz_matches("biz_small_nm", "전문")) > 30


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


# ---------------------------------------------------------------- 2026-11-09 횟집 사장님 대화에서 찾은 것
BUILTIN_HUB = (date(2023, 11, 1), date(2024, 12, 31))


def _card(ds: str, start: str, end: str, kind: str = "single", **kw) -> dict:
    return {"kind": kind, "metric_id": "card_amt", "dataset_ids": [ds], "period": "M",
            "targets": [["대정읍", start, end]], **kw}  # fmt: skip


def test_짧은_행사를_달_단위로_보면_묻힐_수_있다고_알리고_일_단위_대안을_준다():
    """4일 축제(11/28~12/1)가 카드 두 달(61일) 합계에 섞임.
    예전엔 화면만 «달로 묶어 봅니다»였고 AI는 몰랐음."""
    res = check(_card("center:1-07", "2024-11-28", "2024-12-01"), hub_coverage=BUILTIN_HUB)
    p = next(p for p in res.problems if p.code == "MONTHLY_SHORT_EVENT")
    assert p.severity == "warn" and "4일이 61일" in p.detail and "방문인구" in p.detail
    assert p.suggest == ["hub:583", "center:4-11"]  # 내장 허브가 먼저 (CSV 없이 됨), 센터는 계열 하나
    # 2025년 축제: 내장 허브 밖, 유동인구 v01은 2025-04로 끝남 → v02만
    res = check(_card("center:1-08", "2025-11-20", "2025-11-23"), hub_coverage=BUILTIN_HUB)
    p = next(p for p in res.problems if p.code == "MONTHLY_SHORT_EVENT")
    assert p.suggest == ["center:4-11"]


def test_달에_맞춘_기간이나_현황은_묻힌다는_주의를_내지_않는다():
    whole = check(_card("center:1-07", "2024-11-01", "2024-12-31"))
    assert not {"MONTHLY_SHORT_EVENT", "MONTHLY_ROUNDED"} & {p.code for p in whole.problems}
    status = check(_card("center:1-07", "2024-11-28", "2025-01-15", kind="status"))
    codes = {p.code for p in status.problems}
    assert "MONTHLY_ROUNDED" in codes and "MONTHLY_SHORT_EVENT" not in codes


def test_지역_칸으로_좁히면_비교_지역이_빠지니_막는다():
    """«시군구»가 좁히기 기본 칸이었음. 시군구·도심구분으로 좁히면 비교 지역이 사라짐 (2026-11-09)."""
    for col in ("city", "area_type"):
        res = check(
            _card("center:1-07", "2024-11-01", "2024-11-30", filters=[{"column": col, "contains": "x"}])
        )
        p = next(p for p in res.problems if p.code == "FILTER_REGION")
        assert not res.ok and "지역 칸" in p.detail
    ok = check(
        _card("center:1-07", "2024-11-01", "2024-11-30", filters=[{"column": "biz_nm", "contains": "한식"}])
    )
    assert not {"FILTER_REGION", "FILTER_COLUMN"} & {p.code for p in ok.problems}


def test_유동인구_v01을_골라도_2025년_축제는_v02_파일로_받는다():
    """명세를 잘못 읽어 끝난 v01(4-10)을 계속 갱신으로 알았음.
    그래서 2025년 축제에 센터에 없는 v01 파일을 안내했음 (2026-11-09)."""
    from oreum.data.ingest import expected_months

    form = {"kind": "single", "metric_id": "pop_visit", "dataset_ids": ["center:4-10"], "period": "D",
            "targets": [["대정읍", "2025-11-20", "2025-11-23"]]}  # fmt: skip
    res = check(form)
    # 사건 전 비교 기간(2024-11~)이 v01에 걸침: 예전엔 v02만으로는 «비교 기간을 채울 수 없음»으로 막혔음
    assert res.ok, res.problems
    need = expected_months(draft(form), res)
    assert need["center:4-10"][-1] == "2025-04" and need["center:4-11"][-1] == "2025-11"
    assert "VERSION_JOIN" in {p.code for p in res.problems}


def test_판_경계에_걸친_기간은_판을_이어_붙이고_알린다():
    from oreum.data.ingest import expected_months

    form = {"kind": "status", "metric_id": "pop_visit", "dataset_ids": ["center:4-11"], "period": "D",
            "targets": [["대정읍", "2025-01-01", "2025-12-31"]]}  # fmt: skip
    res = check(form)
    assert res.ok, res.problems
    p = next(p for p in res.problems if p.code == "VERSION_JOIN")
    assert p.severity == "warn" and "v01 2024-01~2025-04" in p.detail and "v02 2025-05~2025-12" in p.detail
    need = expected_months(draft(form), res)
    assert (
        need["center:4-10"][0] == "2024-01" and need["center:4-10"][-1] == "2025-04"
    )  # 전년 대비용 앞 해부터
    assert need["center:4-11"][0] == "2025-05" and res.files.manual == 24
    # 카드는 v01·v02가 2025-05~06 겹침 → 겹치는 달은 새 판만 (두 번 더하지 않게)
    card = {**form, "metric_id": "card_amt", "dataset_ids": ["center:1-07"], "period": "M"}
    need = expected_months(draft(card), check(card))
    assert need["center:1-07"][-1] == "2025-04" and need["center:1-08"][0] == "2025-05"


def test_같은_계열의_판을_둘_다_넣어도_한_번만_본다():
    """AI가 dataset_ids에 1-07·1-08을 함께 넣자 주의가 두 번, 파일 수도 두 배였음 (P-20 실측, 2026-11-09)."""
    one = {"kind": "status", "metric_id": "card_amt", "dataset_ids": ["center:1-08"], "period": "M",
           "targets": [["애월읍", "2025-11-01", "2026-10-31"]], "commercial": True}  # fmt: skip
    a, b = check(one), check({**one, "dataset_ids": ["center:1-07", "center:1-08"]})
    assert [p.code for p in a.problems] == [p.code for p in b.problems] and a.files.manual == b.files.manual


def test_제주_전체의_한도_안내는_받을_기간을_사건_기간이라_하지_않는다():
    """«사건 기간(2021-07-01~2024-08-31)이 내장 데이터 밖»이라고 했지만 그 날짜는 예년까지 포함한 받을
    기간이었고, 보는 기간(2024-07~08)은 내장 안이었음. 옮길 수 없는 기간을 옮기라고도 했음 (2026-11-13)."""
    form = {"kind": "islandwide", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
            "targets": [], "fetch_range": ["2024-07-01", "2024-08-31"]}  # fmt: skip
    res = check(form, hub_coverage=(date(2023, 11, 1), date(2026, 8, 31)))
    assert res.hub_calls_needed == 186 * 7 and res.ok  # 예년 여름 세 번 (62일 × 3)만. 전에는 853일
    text = next(p.detail for p in res.problems if p.code == "HUB_QUOTA")
    assert "사건 기간" not in text and "옮겨" not in text
    assert "예년 같은 기간(2021-07-01부터)" in text and "분석할 수 없습니다" in text
    assert "허브 하루 호출 한도 (유동인구)" in text


ISLAND = {
    "kind": "islandwide",
    "metric_id": "pop_visit",
    "dataset_ids": ["hub:583"],
    "period": "D",
    "targets": [],
}
BUNDLE = (date(2023, 11, 1), date(2026, 8, 31))


@pytest.mark.parametrize(
    ("view", "calls"),
    [
        (["2024-07-01", "2024-08-31"], 186 * 7),  # 2021·2022·2023년 여름이 내장 밖
        (["2024-08-01", "2024-08-31"], 93 * 7),  # 한 달이면 기본 한도(950회)로도 받을 수 있음
        (["2026-07-01", "2026-08-31"], 62 * 7),  # 2024·2025년 여름은 내장 안, 2023년만 밖
    ],
)
def test_제주_전체는_보는_기간과_예년_같은_기간만_받는다(view, calls):
    """그 사이(가을·겨울·봄)는 이례성 계산에 쓰지 않는데 통째로 받으려 했음 (2026-11-13 사용자 제보)."""
    res = check({**ISLAND, "fetch_range": view}, hub_coverage=BUNDLE)
    start, end = date.fromisoformat(view[0]), date.fromisoformat(view[1])
    assert res.hub_calls_needed == calls
    assert [(w.start, w.end) for w in res.fetch_windows] == [
        (start.replace(year=start.year - y), end.replace(year=end.year - y)) for y in (3, 2, 1, 0)
    ]
    assert (res.fetch_range.start, res.fetch_range.end) == (start.replace(year=start.year - 3), end)
    assert res.wanted(start) and res.wanted(end.replace(year=end.year - 3))
    assert not res.wanted(date(start.year - 1, 12, 25))  # 그 사이 날은 필요 없음
    assert "fetch_windows" not in res.model_dump()  # 기록·LLM으로는 나가지 않음


def test_첫_화면_추천의_제주_전체_예시는_기본_한도로_받을_수_있다():
    """추천 «제주 전체 캠페인»이 2024 여름(1,302회)이라 기본 한도(1,000회의 95%)를 넘어, 누르면
    계획 확인에서 막혔음. 예시를 바꿀 때는 기본 한도 안에 드는지 여기서 확인 (2026-11-13)."""
    from oreum.data.hub import QUOTA_STOP
    from oreum.report import messages as msg

    year = int(msg.ASK_EXAMPLES["제주 전체 캠페인"].split()[0])
    assert "여름" in msg.ASK_EXAMPLES["제주 전체 캠페인"]
    res = check({**ISLAND, "fetch_range": [f"{year}-07-01", f"{year}-08-31"]}, hub_coverage=BUNDLE)
    assert res.ok and res.hub_calls_needed <= int(1000 * QUOTA_STOP)
    # 지금 내장 데이터로는 허브에서 받을 것이 없어야 함 (2023년 여름을 받느라 40분쯤 걸렸음, 2026-11-13)
    from oreum.data import bundle

    form = {**ISLAND, "fetch_range": [f"{year}-07-01", f"{year}-08-31"]}
    assert check(form, hub_coverage=bundle.coverage()).hub_calls_needed == 0


def test_구간을_나누지_않는_경우는_받을_기간_전체를_쓴다():
    long = check({**ISLAND, "fetch_range": ["2024-01-01", "2025-06-30"]}, hub_coverage=BUNDLE)
    assert long.fetch_windows == [] and long.wanted(date(2022, 12, 25))  # 1년 넘게 보면 구간이 겹침
    for case in FORM_CASES[:6]:  # 효과 판정·현황은 사이 기간을 씀 (사건 전 흐름, 전년 같은 달)
        res = check(case["form"])
        if case["form"]["kind"] != "islandwide":
            assert res.fetch_windows == [] and res.wanted(res.fetch_range.start)


def test_사건_기간이_내장_밖이면_한도_안내가_내장으로_분석한다고_하지_않는다():
    """«내장 데이터로 분석합니다»라고 했지만 사건 기간이 없어 막혔음 (2026-11-10 패키지 점검 ⑤)."""
    form = {**FORM_CASES[0]["form"], "targets": [["대정읍", "2025-11-20", "2025-11-23"]]}
    res = check(form, hub_coverage=(date(2023, 11, 1), date(2025, 2, 20)))
    text = next(p.detail for p in res.problems if p.code == "HUB_QUOTA")
    assert "분석할 수 없습니다" in text and "내장 데이터로 분석합니다" not in text
    assert "센터 CSV" in text  # 같은 지표의 센터 대안을 함께 안내
