"""LLM 계획 루프 — 가짜 클라이언트로 루프 제어를 시험합니다 (API 호출·비용 없음)."""

from datetime import date
from types import SimpleNamespace as NS

import pytest

from oreum.plan.form import FormError, draft_from_form
from oreum.plan.loop import PLAN_SCHEMA, PlanSession, _header, tools
from oreum.plan.mask import mask_numbers
from oreum.rules import default_rules

R = default_rules()
TODAY = date(2026, 11, 4)
FULL_HUB = (date(2019, 1, 1), date(2026, 7, 31))

PLAN = {
    "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
    "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
}  # fmt: skip
BAD = {**PLAN, "targets": [{"emd_nm": "대정읍", "start": "2017-11-24", "end": "2017-11-26"}]}


def use(name, args, i=0):
    return NS(type="tool_use", id=f"tu_{name}_{i}", name=name, input=args)


def reply(*blocks, stop="tool_use"):
    return NS(content=list(blocks), stop_reason=stop, usage=NS(input_tokens=100, output_tokens=20))


class FakeClient:
    """미리 정한 응답을 차례로 돌려주고, 받은 요청을 기록합니다."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = self

    def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})  # 그때의 대화를 복사해 둠
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def session(client, **kw):
    """루프 동작(되묻기·한도·고치기)을 보는 시험이라 사용자 말 점검은 기본으로 끔 (짜인 가짜 AI의 계획이
    질문과 맞지 않음). 그 점검은 아래 «사용자가 말한 것과 견주기» 시험이 켜서 봅니다."""
    kw.setdefault("said_check", False)
    return PlanSession(client, R, today=TODAY, hub_coverage=FULL_HUB, **kw)


def test_검색_점검_제출로_계획을_만든다():
    client = FakeClient(
        reply(use("search_spec", {"query": "방문객", "source": "any"})),
        reply(use("plan_check", PLAN)),
        reply(use("submit_plan", PLAN)),
    )
    res = session(client).start("2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나")
    assert res.status == "submitted" and res.check.ok and res.tool_calls == 3
    assert res.draft.targets[0].emd_cd == "50130250" and res.draft.rain.use
    assert len(res.llm_calls) == 3 and all(c.stage == "plan" and c.input_tokens == 100 for c in res.llm_calls)
    req = client.requests[0]
    assert req["model"] == R.llm.model and req["output_config"] == {"effort": R.llm.effort}
    assert "temperature" not in req and req["system"][0]["cache_control"] == {"type": "ephemeral"}
    first = req["messages"][0]["content"]
    assert first.startswith("오늘: 2026-11-04") and "질문: 2024.11.28~12.1 대정읍" in first


def test_질문_속_금액은_가려서_보낸다():
    client = FakeClient(reply(use("submit_plan", PLAN)))
    session(client).start("예산 3억 들인 2024.10.15~17 중문동 국제행사 효과")
    assert "예산 [수치] 들인 2024.10.15~17 중문동" in client.requests[0]["messages"][0]["content"]


def test_되묻기에서_멈추고_답을_받아_이어_간다():
    client = FakeClient(
        reply(use("ask_user", {"question": "어느 해 축제인가요?", "options": ["2024년", "2025년"]})),
        reply(use("submit_plan", PLAN)),
    )
    s = session(client)
    res = s.start("방어축제 효과 있었어?")
    assert res.status == "ask_user" and res.ask.options == ["2024년", "2025년"]
    res = s.answer("2024년")
    assert "답: 2024년" in res.log and res.log.index("답: 2024년") > 0  # 되묻기에 한 답도 기록에
    assert res.status == "submitted"
    last_user = client.requests[1]["messages"][-1]["content"]
    assert last_user[0]["type"] == "tool_result" and "2024년" in last_user[0]["content"]


BANGEO_25 = {**PLAN, "targets": [{"emd_nm": "대정읍", "start": "2025-11-20", "end": "2025-11-23"}]}


@pytest.mark.parametrize(
    ("first", "answer", "plan", "changed"),
    [
        # 실측: 들불축제를 물었는데 되묻기에서 방어축제를 고름 → 보고서 제목·AI 설명은 들불축제였음
        ("들불축제 때 사람 얼마나 왔어요", "2025년 방어축제(대정읍) 때 방문객 보기", BANGEO_25, True),
        ("애월읍 축제 효과", "대정읍 2025.11.20~11.23으로 보기", BANGEO_25, True),  # 지역이 바뀜
        ("한림읍 방어축제 효과", "2025년", BANGEO_25, True),  # 말한 지역이 계획에 없음
        # 처음 질문에 없던 것을 답에서 정한 것은 바뀐 것이 아님
        ("방어축제 효과 있었어?", "2025년", BANGEO_25, False),
        ("축제 효과 있었어?", "대정읍 방어축제 2025년", BANGEO_25, False),
        ("대정읍 방어축제 효과", "2025.11.20~11.23", BANGEO_25, False),
        (
            "사람들이 오라고 한 중앙로 행사 효과",
            "대정읍 2025년",
            BANGEO_25,
            False,
        ),  # 지역 아님
    ],
)
def test_되묻기에서_주제가_바뀌면_계획의_질문에_답을_붙인다(first, answer, plan, changed):
    client = FakeClient(reply(use("ask_user", {"question": "어느 것인가요?", "options": []})),
                        reply(use("submit_plan", plan)))  # fmt: skip
    s = session(client)
    s.start(first)
    res = s.answer(answer)
    assert res.status == "submitted"
    want = f"{first} (되묻기에서 바꿈: {answer})" if changed else first
    assert res.draft.question == want


def test_업종_표에_없는_거르기_말은_AI가_고쳐서_다시_낸다():
    """«카페»를 중분류로 거르면 0행. 점검이 소분류 «커피전문점»을 알려 AI가 고침 (2026-11-16)."""
    pos = {
        **PLAN, "kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
        "targets": [{"emd_nm": "애월읍", "start": "2025-01-01", "end": "2025-06-30"}],
        "filters": [{"column": "biz_mid_nm", "contains": "카페"}],
    }  # fmt: skip
    good = {**pos, "filters": [{"column": "biz_small_nm", "contains": "커피전문점"}]}
    client = FakeClient(reply(use("submit_plan", pos)), reply(use("submit_plan", good, 1)))
    res = session(client).start("애월읍 카페 매출 2025년 상반기")
    assert res.status == "submitted" and len(res.revisions) == 1 and res.revisions[0].problem == "FILTER_WORD"
    told = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "«커피전문점»" in told and "biz_small_nm" in told
    assert res.draft.filters[0].contains == "커피전문점"


def test_AI_머리말의_포스_기간은_끝_달까지로_나간다():
    """전에는 «2018-11~»(지금도 갱신)로 나가 AI가 센터에 없는 2025-11~2026-10을 요구했음 (2026-11-16)."""
    from oreum.plan.loop import center_periods

    pos = [line for line in center_periods() if "포스" in line]
    assert len(pos) == 3 and all(line.endswith("월: 2018-11~2025-10") for line in pos), pos


def test_점검에_걸리면_고쳐서_다시_낸다():
    client = FakeClient(
        reply(use("plan_check", BAD)),
        reply(use("plan_check", PLAN, 1)),
        reply(use("submit_plan", PLAN)),
    )
    res = session(client).start("2017년 대정읍 축제 효과")
    assert res.status == "submitted" and len(res.revisions) == 1
    assert "DATE_OUT_OF_RANGE" in res.revisions[0].problem
    sent = client.requests[1]["messages"][-1]["content"][0]
    assert "DATE_OUT_OF_RANGE" in sent["content"]


def test_ok가_아닌_계획은_제출을_받지_않는다():
    client = FakeClient(reply(use("submit_plan", BAD)), reply(use("submit_plan", PLAN, 1)))
    res = session(client).start("시험")
    assert res.status == "submitted"
    rejected = client.requests[1]["messages"][-1]["content"][0]
    assert rejected["is_error"] and "제출할 수 없습니다" in rejected["content"]


def test_수정이_3번을_넘으면_폼_모드():
    client = FakeClient(*[reply(use("plan_check", BAD, i)) for i in range(4)])
    res = session(client).start("시험")
    assert res.status == "form_mode" and res.reason == "LIMIT_REVISIONS"
    assert res.draft is not None and not res.check.ok  # 마지막 초안과 문제를 폼에 넘김


def test_도구_호출이_12번을_넘으면_폼_모드():
    client = FakeClient(
        *[reply(use("search_spec", {"query": "사람", "source": "any"}, i)) for i in range(13)]
    )
    res = session(client).start("시험")
    assert res.status == "form_mode" and res.reason == "LIMIT_TOOLS"


def test_시간이_넘으면_폼_모드():
    t = iter([0.0, 0.0, 999.0])
    client = FakeClient(reply(use("search_spec", {"query": "사람", "source": "any"})))
    res = session(client, clock=lambda: next(t)).start("시험")
    assert res.reason == "LIMIT_TIME"


def _ask(i):
    return reply(use("ask_user", {"question": f"되묻기 {i}", "options": ["예", "아니오"]}, i))


def test_사용자가_답을_고민한_시간은_시간_한도에_넣지_않는다():
    """전에는 첫 질문부터 시계가 돌아 되묻기에 천천히 답하면 바로 폼으로 넘어갔음 (2026-11-07)."""
    now = [0.0]
    client = FakeClient(_ask(0), _ask(1), reply(use("submit_plan", PLAN)))
    s = session(client, clock=lambda: now[0])
    assert s.start("카페 창업에 대해서").status == "ask_user"
    now[0] += 50  # 사용자가 읽고 직접 입력
    assert s.answer("애월").status == "ask_user"
    now[0] += 50  # 누적 100초 > max_seconds 60
    res = s.answer("작년")
    assert res.status == "submitted" and res.ask is None


def test_도구_호출_한도는_사용자_답_한_번_사이마다_센다():
    search = [reply(use("search_spec", {"query": "카페", "source": "any"}, i)) for i in range(5)]
    rounds = [*search, _ask(0), *search, _ask(1), *search, reply(use("submit_plan", PLAN))]
    s = session(FakeClient(*rounds))
    s.start("카페 창업에 대해서")
    s.answer("애월")
    res = s.answer("매출")
    assert res.status == "submitted" and res.tool_calls == 18  # 기록은 전체 수, 한도(12)는 차례마다


def test_되묻기가_8번을_넘으면_폼_모드():
    from oreum.plan.loop import MAX_ASKS

    s = session(FakeClient(*[_ask(i) for i in range(MAX_ASKS + 1)]))
    res = s.start("카페 창업에 대해서")
    for k in range(MAX_ASKS):
        assert res.status == "ask_user"
        res = s.answer(f"답 {k}")
    assert res.status == "form_mode" and res.reason == "LIMIT_ASKS"


@pytest.mark.parametrize(
    ("responses", "reason"),
    [
        ([RuntimeError("알 수 없는 오류")], "LLM_ERROR"),
        ([reply(stop="refusal")], "LLM_REFUSAL"),
        ([reply(stop="max_tokens")], "LLM_MAX_TOKENS"),
        ([reply(NS(type="text", text="좋아요"), stop="end_turn")] * 3, "NO_SUBMIT"),  # 재촉 2번 뒤
    ],
)
def test_실패하면_폼_모드(responses, reason):
    assert session(FakeClient(*responses)).start("시험").reason == reason


def test_키가_없으면_바로_폼_모드():
    res = session(None).start("시험")
    assert res.status == "form_mode" and res.reason == "LLM_UNAVAILABLE" and res.tool_calls == 0


def test_제출하지_않고_끝나면_한_번_다시_부탁한다():
    client = FakeClient(
        reply(NS(type="text", text="계획을 세웠습니다"), stop="end_turn"), reply(use("submit_plan", PLAN))
    )
    res = session(client).start("시험")
    assert res.status == "submitted"
    assert "submit_plan" in client.requests[1]["messages"][-1]["content"]


def test_모르는_읍면동은_도구_오류로_돌려준다():
    wrong = {**PLAN, "targets": [{"emd_nm": "함덕리", "start": "2024-11-28", "end": "2024-12-01"}]}
    client = FakeClient(reply(use("plan_check", wrong)), reply(use("submit_plan", PLAN)))
    res = session(client).start("시험")
    err = client.requests[1]["messages"][-1]["content"][0]
    assert err["is_error"] and "함덕리" in err["content"] and res.status == "submitted"


def test_도구_정의는_strict이고_캐시_지점이_있다():
    t = tools()
    assert [x["name"] for x in t] == ["search_spec", "plan_check", "ask_user", "submit_plan"]
    assert all(x["strict"] and x["input_schema"]["additionalProperties"] is False for x in t)
    assert t[-1]["cache_control"] == {"type": "ephemeral"}
    assert set(PLAN_SCHEMA["required"]) == set(PLAN_SCHEMA["properties"])


def test_폼_입력_변환():
    d = draft_from_form(PLAN, "질문")
    assert d.kind == "single" and d.rain.source == "kma_asos"
    island = {
        **PLAN,
        "kind": "islandwide",
        "targets": [],
        "period_range": {"start": "2024-07-01", "end": "2024-08-31"},
    }
    assert draft_from_form(island, "q").fetch_range.end == date(2024, 8, 31)
    with pytest.raises(FormError, match="기간이 없습니다"):
        draft_from_form({**island, "period_range": None}, "q")


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        ("예산 3억 들인 2024.10.15~17 중문동 국제행사", "예산 [수치] 들인 2024.10.15~17 중문동 국제행사"),
        ("2024.5.4~6 우도 땅콩축제", "2024.5.4~6 우도 땅콩축제"),
        ("이도2동에 1,200명 모인 2024년 3월 5일 행사", "이도2동에 [수치]명 모인 2024년 3월 5일 행사"),
        ("참가비 15,000원, 30% 할인", "참가비 [수치], [수치]% 할인"),
        ("구좌 3/1, 성산 4/1, 표선 5/1(2024)부터", "구좌 3/1, 성산 4/1, 표선 5/1(2024)부터"),
        ("12/31 행사에 300명", "12/31 행사에 [수치]명"),
        # 두 자리 연도·날짜 범위는 남김 (2026-11-07 처음 보는 시험셋에서 찾음)
        ("중문 24년 7/20~21 버스킹", "중문 24년 7/20~21 버스킹"),
        ("노형 근무인구 23년12월부터 24년3월까지", "노형 근무인구 23년12월부터 24년3월까지"),
        ("'24년 여름 24.7.20 행사", "'24년 여름 24.7.20 행사"),
        ("작년 5월 24~25일 걷기행사", "작년 5월 24~25일 걷기행사"),
        ("예산 12.5억, 1.5만 명", "예산 [수치], [수치] 명"),
        ("10년 된 가게 매출 3천만원", "10년 된 가게 매출 [수치]"),
    ],
)
def test_숫자_가리기(text, expect):
    assert mask_numbers(text) == expect


# ---------------------------------------------------------------- 비 확인은 코드가 켬 (2026-11-16)
# 실제 AI가 세운 효과 계획 11건 중 6건이 rain_use=false로 와서 판정 상한이 «약함»으로 내려갔음
# (효과 39.7%, 40번 중 1번꼴인 계획이 «근거 약함»). 폼이 기본으로 켜는 것과 같은 조건으로 코드가 켭니다.
NO_RAIN = {**PLAN, "rain_use": False}
MONTHLY = {
    **NO_RAIN, "metric_id": "card_amt", "dataset_ids": ["center:1-07"], "period": "M",
    "targets": [{"emd_nm": "대정읍", "start": "2024-11-01", "end": "2024-11-30"}],
}  # fmt: skip
STATUS_D = {
    **NO_RAIN,
    "kind": "status",
    "targets": [{"emd_nm": "대정읍", "start": "2024-01-01", "end": "2024-06-30"}],
}
MULTI = {
    **NO_RAIN, "kind": "multi",
    "targets": [{"emd_nm": n, "start": "2024-11-28", "end": "2024-12-01"} for n in ("대정읍", "안덕면")],
}  # fmt: skip
ISLAND = {**NO_RAIN, "kind": "islandwide", "targets": [],
          "period_range": {"start": "2024-07-01", "end": "2024-08-31"}}  # fmt: skip


@pytest.mark.parametrize(
    ("plan", "on"),
    [(NO_RAIN, True), (MULTI, True), (PLAN, True), (MONTHLY, False), (STATUS_D, False), (ISLAND, False)],
)
def test_AI가_비_확인을_빼도_일_단위_효과_계획이면_코드가_켠다(plan, on):
    res = session(FakeClient(reply(use("submit_plan", plan)))).start("2024.11.28~12.1 대정읍 방어축제 효과")
    assert res.draft is not None and res.draft.rain.use is on
    assert res.draft.rain.source == ("kma_asos" if on else "none")
    if on:  # 켜지면 «강수 자료 없음» 주의가 없고 상한이 내려가지 않음
        assert res.status == "submitted" and res.check.expected.cap == "strong"
        assert "RAIN_MISSING" not in {p.code for p in res.check.problems}


def test_내장_강수_자료가_없으면_켜지_않고_기간을_못_덮으면_주의가_뜬다(monkeypatch):
    from oreum.data import bundle

    monkeypatch.setattr(bundle, "rain_coverage", lambda: None)
    res = session(FakeClient(reply(use("submit_plan", NO_RAIN)))).start("대정읍 방어축제 효과")
    assert not res.draft.rain.use and res.check.expected.cap == "weak"
    monkeypatch.setattr(bundle, "rain_coverage", lambda: (date(2025, 1, 1), date(2025, 12, 31)))
    res = session(FakeClient(reply(use("submit_plan", NO_RAIN)))).start("대정읍 방어축제 효과")
    rain = [p for p in res.check.problems if p.code == "RAIN_MISSING"]
    assert res.draft.rain.use and rain and "덮지 않아" in rain[0].detail and res.check.expected.cap == "weak"


def test_폼과_AI_계획이_같은_함수로_비_확인_기본값을_정한다(monkeypatch):
    from oreum.data import bundle
    from oreum.plan.form import rain_default

    assert rain_default("D") and not rain_default("M")
    monkeypatch.setattr(bundle, "rain_coverage", lambda: None)
    assert not rain_default("D")


# ---------------------------------------------------------------- 기간 없는 현황은 자료가 있는 최근 기간으로
# 프롬프트의 기본값(오늘 기준 지난달까지 최근 12개월)이 내장 자료(2026-08-31까지) 밖이라, 기간을 말하지
# 않은 현황 질문마다 «자료가 8월까지라 볼 수 없습니다. 어떻게 할까요?»라고 되물었음 (2026-11-16).
def _status(ds, metric, period, start, end, kind="status"):
    return {
        "kind": kind, "metric_id": metric, "dataset_ids": [ds], "period": period,
        "targets": [{"emd_nm": "애월읍", "start": start, "end": end}], "period_range": None,
        "direction": "two", "commercial": False, "rain_use": False, "filters": [],
    }  # fmt: skip


RECENT = _status("hub:583", "pop_visit", "D", "2025-11-01", "2026-10-31")
BUILTIN = (date(2023, 7, 1), date(2026, 8, 31))
ASK_AGAIN = reply(use("ask_user", {"question": "?", "options": []}))  # 고칠 것을 본 가짜 AI가 되묻는 답


def _offline_session(client, **kw):
    from oreum.pipeline import offline_check

    kw.setdefault("hub_coverage", BUILTIN)
    return PlanSession(client, R, today=date(2026, 11, 16), extra_check=offline_check(R), offline=True, **kw)


def test_기간을_말하지_않은_현황은_자료가_있는_최근_12개월로_당겨_통과한다():
    client = FakeClient(reply(use("plan_check", RECENT)), reply(use("submit_plan", RECENT, 1)))
    res = _offline_session(client).start("애월읍 방문객 요즘 어때")
    assert res.status == "submitted" and res.check.ok and not res.revisions
    t = res.draft.targets[0]
    assert (t.start, t.end) == (date(2025, 9, 1), date(2026, 8, 31)) == res.moved
    # 점검만 할 때는 AI에게도 옮겼다고 알림 (같은 계획을 그대로 제출하면 됨)
    told = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "2025-09-01" in told and "period_moved" in told
    assert any("2025-09-01" in line for line in res.log)


@pytest.mark.parametrize(
    "question", ["애월읍 방문객 2025년 11월부터 2026년 10월까지", "애월읍 방문객 최근 12개월"]
)
def test_기간을_말했으면_당기지_않고_전처럼_고칠_것으로_돌려준다(question):
    client = FakeClient(reply(use("submit_plan", RECENT)), ASK_AGAIN)
    res = _offline_session(client).start(question)
    assert res.status == "ask_user" and res.moved is None
    assert "HUB_OFFLINE" in {p.code for p in res.check.problems}


def test_되묻기에서_기간을_확인받았으면_당기지_않는다():
    ask = {"question": "2025년 11월~2026년 10월로 볼까요?", "options": ["네"]}
    client = FakeClient(
        reply(use("ask_user", ask)),
        reply(use("submit_plan", RECENT)),
        reply(use("ask_user", {"question": "?", "options": []}, 1)),
    )
    s = _offline_session(client)
    s.start("애월읍 방문객 요즘 어때")
    res = s.answer("네")
    assert res.moved is None and not res.check.ok


def test_센터_데이터는_명세의_끝_달까지로_당긴다():
    plan = _status("center:1-01", "card_amt", "M", "2025-11-01", "2026-10-31")  # 명세의 끝 달 2018-12
    res = _offline_session(FakeClient(reply(use("submit_plan", plan)))).start("애월읍 카드 매출 어때")
    t = res.draft.targets[0]
    assert res.status == "submitted" and (t.start, t.end) == (date(2018, 1, 1), date(2018, 12, 31))


@pytest.mark.parametrize(
    "plan",
    [
        _status("hub:583", "pop_visit", "D", "2026-10-01", "2026-10-04", kind="single"),  # 효과 계획
        {**RECENT, "kind": "islandwide", "targets": [],
         "period_range": {"start": "2026-09-01", "end": "2026-10-31"}},  # 제주 전체
        _status("center:1-08", "card_amt", "M", "2025-11-01", "2026-10-31"),  # 끝 달을 모르는 센터 데이터
        _status("hub:583", "pop_visit", "D", "2025-01-01", "2025-06-30"),  # 자료 안의 기간
    ],
)  # fmt: skip
def test_효과_제주_전체_끝을_모르는_데이터_자료_안의_기간은_당기지_않는다(plan):
    client = FakeClient(reply(use("submit_plan", plan)), ASK_AGAIN)
    res = _offline_session(client).start("애월읍 어때")
    assert res.moved is None
    got = res.draft.targets[0] if res.draft.targets else res.draft.fetch_range
    want = plan["targets"][0] if plan["targets"] else plan["period_range"]
    assert (got.start.isoformat(), got.end.isoformat()) == (want["start"], want["end"])


def test_인터넷_보충을_켠_허브_계획은_당기지_않는다():
    """보충을 켜면 내장 기간 밖도 허브에서 받으므로 자료 끝을 내장 기간으로 보지 않음."""
    client = FakeClient(reply(use("submit_plan", RECENT)))
    res = PlanSession(client, R, today=date(2026, 11, 16), hub_coverage=BUILTIN).start("애월읍 방문객 어때")
    assert res.moved is None and res.draft.targets[0].end == date(2026, 10, 31)


KEEP = [  # 날짜라 그대로 남아야 하는 글 (가려진 곳이 없어야 함)
    # 전부터 남던 표기
    "10/5~10/9 탐라문화제",
    "2025.5.3~5.5 성산읍 플리마켓",
    "24.10.5~10.9 탐라문화제",
    "10월 5일~9일 탐라문화제",
    "2024-10-05 ~ 2024-10-09",
    # 연도 없는 «월.일» 범위 (2026-11-16 실제 AI 20명분에서 «시작일이 가려져 있어»라고 되물음)
    "2024년 탐라문화제(10.5~10.9) 기간",
    "5.3~5.5 성산읍 플리마켓",
    "작년 10.5-10.9",
    "작년 10.5–10.9 행사",
    "10.5.~10.9. 탐라문화제",
    "10. 5 ~ 10. 9 탐라문화제",
    "10.5일~10.9일 탐라문화제",
    "10.5(토)~10.9(수) 탐라문화제",
    "10.5부터 10.9까지 탐라문화제",
    "10.05~10.09 탐라문화제",
    "12.28~1.2 연말 행사",
    "작년 9.14~18 추석 연휴",
    "10.5~10.9 개최된 행사",
    "10.5~10.9 만에 끝난 행사",
    "11.28~12.1 대정읍 방어축제",
]
MASKED = [  # 날짜가 아닌 소수는 계속 가림 (글, 가린 뒤)
    ("성장률 3.5% 목표", "성장률 [수치]% 목표"),
    ("예산 1.5억 들인 행사", "예산 [수치] 들인 행사"),
    ("매출이 2.5배", "매출이 [수치]배"),
    ("비율 0.7", "비율 [수치]"),
    ("점수 10.5 받은 가게", "점수 [수치] 받은 가게"),  # 범위가 아닌 홀로 선 «월.일» 꼴
    ("10.5부터 늘었나", "[수치]부터 늘었나"),  # 끝이 없는 «부터»도 홀로 선 것
    ("할인율 3.5~4.5% 행사", "할인율 [수치]~4.5% 행사"),  # 단위가 붙은 범위 (뒤 숫자는 전부터 «~» 뒤라 남음)
    ("예산 1.5~2.5억", "예산 [수치]~[수치]"),
    ("매출 1.5-2.5배", "매출 [수치]-[수치]배"),
    ("방문객 1.5~2.5만 명", "방문객 [수치]~[수치] 명"),
    ("13.5~13.9 구간", "[수치]~13.9 구간"),  # 13월은 없음
    ("10.32~10.35 구간", "[수치]~10.35 구간"),  # 32일은 없음
    ("0.5~0.9 사이", "[수치]~0.9 사이"),
    ("3.5~4 사이", "[수치]~4 사이"),  # «월.일~일»은 뒤 날이 더 클 때만 날짜
    ("1,210.5~10.9", "[수치]~10.9"),
]


@pytest.mark.parametrize("text", KEEP)
def test_날짜_표기는_가리지_않는다(text):
    assert mask_numbers(text) == text


@pytest.mark.parametrize(("text", "expect"), MASKED)
def test_날짜가_아닌_소수는_계속_가린다(text, expect):
    assert mask_numbers(text) == expect


def test_화면에서_영리를_고르면_AI가_빠뜨려도_계획에_넣는다():
    """사용자가 직접 고른 값을 AI의 답에 맡기지 않음 (2026-11-16 활용 목적을 영리 체크로 바꾸며)."""
    assert PLAN["commercial"] is False  # 가짜 AI는 영리가 아니라고 냄
    client = FakeClient(reply(use("plan_check", PLAN)), reply(use("submit_plan", PLAN)))
    res = session(client, commercial=True).start("방어축제 효과", purpose="영리 (가게 홍보 등)")
    assert res.status == "submitted" and res.draft.commercial
    assert "활용 목적: 영리 (가게 홍보 등)" in client.requests[0]["messages"][0]["content"]
    plain = FakeClient(reply(use("submit_plan", PLAN)))
    res = session(plain).start("방어축제 효과")  # 고르지 않으면 머리말에 줄이 없고 AI가 낸 그대로
    assert not res.draft.commercial and "활용 목적" not in plain.requests[0]["messages"][0]["content"]


def test_Agent_기록과_활용_목적():
    client = FakeClient(
        reply(use("search_spec", {"query": "방문객", "source": "any"})),
        reply(use("plan_check", BAD)),
        reply(use("submit_plan", PLAN)),
    )
    res = session(client).start("2024.11.28~12.1 대정읍 방어축제 뒤 방문객", purpose="논문·사업계획서")
    assert res.log[0].startswith("질문: ")  # 무엇을 물었는지부터 (2026-11-16)
    assert res.log[1].startswith("명세 검색: «방문객» → 후보")
    assert "고칠 것 있음" in res.log[2] and "자료 기간 밖" in res.log[2] and "DATE_" not in res.log[2]
    assert res.log[3].startswith("계획 제출: 통과")
    assert "활용 목적: 논문·사업계획서" in client.requests[0]["messages"][0]["content"]


@pytest.mark.parametrize(
    ("change", "ok"),
    [
        ({}, True),
        ({"targets": [{"emd_nm": "없는동", "start": "2024-11-28", "end": "2024-12-01"}]}, False),
        ({"targets": [{"emd_nm": "서귀포시", "start": "2024-11-28", "end": "2024-12-01"}]}, False),
        ({"dataset_ids": ["hub:999"]}, False),
        ({"dataset_ids": ["hub:612"]}, False),  # 허브 버스 데이터: 아직 읍면동끼리 못 견줌 (NOT_REGIONAL)
        ({"metric_id": "secret_value"}, False),
        ({"targets": [{"emd_nm": "대정읍", "start": "2024/11/28", "end": "2024-12-01"}]}, False),
    ],
)
def test_계획_도구_칸은_목록_밖_값을_받지_않는다(change, ok):
    """strict 도구 스키마에 읍면동·데이터·지표를 목록으로, 날짜를 날짜 모양으로 박아
    AI가 없는 지역·데이터를 낼 수 없게 함 (2026-11-06 LLM 출구 막기)."""
    import jsonschema

    from oreum.plan.loop import EMD_NAMES

    plan = {**PLAN, "filters": [], "focus": "trend", **change}
    checker = jsonschema.Draft202012Validator(PLAN_SCHEMA, format_checker=jsonschema.FormatChecker())
    assert checker.is_valid(plan) is ok
    assert len(EMD_NAMES) == 43


def test_덧붙인_점검이_막으면_제출하지_못하고_되묻는다():
    """인터넷 보충이 꺼져 있으면 내장 데이터로 분석할 수 없는 계획을 점검에서 막음 (2026-11-07)."""
    from oreum.schema.plan import Problem

    def offline(draft, check):
        p = Problem(code="HUB_OFFLINE", severity="error", field="fetch_range", detail="내장 데이터 밖")
        return check.model_copy(update={"ok": False, "problems": [*check.problems, p]})

    client = FakeClient(reply(use("submit_plan", PLAN)), _ask(0))
    res = session(client, extra_check=offline).start("2024 방어축제")
    assert (
        res.status == "ask_user"
        and "HUB_OFFLINE" in client.requests[1]["messages"][-1]["content"][0]["content"]
    )


def test_머리말에_인터넷_보충이_꺼졌는지_적는다():
    cov = (date(2023, 11, 1), date(2024, 12, 31))
    assert "인터넷 보충 꺼짐" in _header(date(2026, 11, 7), cov, offline=True)
    assert "인터넷 보충 꺼짐" not in _header(date(2026, 11, 7), cov)


def test_머리말의_센터_카드_기간은_v01_시작부터():
    head = _header(date(2026, 11, 7), (date(2023, 11, 1), date(2024, 12, 31)))
    assert "카드 이용 현황(읍면동), 월: v01 2017-01~2025-06, v02 2025-05~" in head


def test_머리말은_분석할_수_있는_센터_데이터를_모두_명세에서_적는다():
    """손으로 적던 머리말에 유동인구 v02(2025-05~)가 없어 2025년 방어축제를 선택지에서 뺐음 (2026-11-09)."""
    import re

    from oreum.plan.check import analyzable
    from oreum.spec import load_spec

    head = _header(date(2026, 11, 9), (date(2023, 11, 1), date(2024, 12, 31)))
    assert "내국인 유동인구(읍면동), 일: v01 2017-01~2025-04, v02 2025-05~" in head
    for d in load_spec():
        if d.source == "center" and d.metrics and analyzable(d):
            assert re.sub(r"_v\d+$", "", d.name_ko) in head, d.id
    # 행사표: 해마다 날짜, 아직 안 열린 해 표시
    assert "방어축제(대정읍): 2024-11-28~2024-12-01, 2025-11-20~2025-11-23" in head
    assert "2026-11-19~2026-11-22(아직 안 열림" in head


# ---------------------------------------------------------------- 사용자가 말한 것과 견주기 (2026-11-08)


def _ask_use(q="맞나요?", opts=("예", "아니요"), i=0):
    return use("ask_user", {"question": q, "options": list(opts)}, i)


def _said(client, **kw):
    return session(client, said_check=True, **kw)


def _last_result(client) -> str:
    return client.requests[-1]["messages"][-1]["content"][0]["content"]


def test_말한_달과_다르게_세우면_AI에게_고칠_것으로_돌려준다():
    """실제 AI 기록 D-14: «2024년 9월»이라 답했는데 4월로 세움 → 이제 AI가 점검에서 보고 고침."""
    wrong = {
        **PLAN,
        "kind": "single",
        "targets": [{"emd_nm": "중앙동", "start": "2024-04-01", "end": "2024-04-30"}],
    }
    right = {**wrong, "targets": [{"emd_nm": "중앙동", "start": "2024-09-01", "end": "2024-09-30"}]}
    client = FakeClient(reply(use("plan_check", wrong)), reply(use("plan_check", right, 1)),
                        reply(use("submit_plan", right, 2)))  # fmt: skip
    res = _said(client).start("중앙동 2024년 9월 한 달 축제 방문객")
    assert res.status == "submitted" and res.draft.targets[0].start == date(2024, 9, 1)
    assert "SAID_DATE" in client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "SAID_DATE" in res.revisions[0].problem


def test_말하지_않은_지역과_행사_날짜는_묻게_하고_답하면_다시_막지_않는다():
    """D-17: «아무거나»에 대정읍 방어축제를 지어냄 → 점검이 막아 AI가 묻고, «응»이라 답하면 그대로 제출."""
    client = FakeClient(
        reply(use("plan_check", PLAN)),
        reply(_ask_use("대정읍 방어축제(2024-11-28~12-01)로 볼까요?", ("응", "다른 행사"), 1)),
        reply(use("submit_plan", PLAN, 2)),
    )
    s = _said(client)
    res = s.start("행사 효과 알려줘")
    first = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "SAID_REGION" in first and "SAID_DAYS" in first and res.status == "ask_user"
    res = s.answer("응")  # 지역·날짜 이름이 답에 없어도 같은 문제로 다시 막지 않음
    assert res.status == "submitted"


def test_질문에_다_있으면_사용자_말_점검은_조용하다():
    client = FakeClient(reply(use("plan_check", PLAN)), reply(use("submit_plan", PLAN, 1)))
    res = _said(client).start("2024.11.28~12.1 대정읍 방어축제 뒤 방문객")
    assert res.status == "submitted" and not res.revisions
    assert not any(p.code.startswith("SAID") for p in res.check.problems)


def test_같은_문제를_계속_무시해도_한_번만_막아_되풀이하지_않는다():
    wrong = {**PLAN, "targets": [{"emd_nm": "중앙동", "start": "2024-04-01", "end": "2024-04-30"}]}
    client = FakeClient(reply(use("plan_check", wrong)), reply(use("submit_plan", wrong, 1)))
    res = _said(client).start("중앙동 2024년 9월 한 달 축제 방문객")
    assert res.status == "submitted"  # 두 번째는 막지 않음 (화면 안내가 사용자에게 알림)


def test_되묻기_답도_사용자_말로_친다():
    """«방어축제 효과»에 AI가 날짜를 묻고, 사용자가 날짜와 지역을 답하면 그 답으로 견줌."""
    client = FakeClient(reply(_ask_use("언제 어디였나요?")), reply(use("plan_check", PLAN, 1)),
                        reply(use("submit_plan", PLAN, 2)))  # fmt: skip
    s = _said(client)
    assert s.start("방어축제 효과 있었어?").status == "ask_user"
    res = s.answer("대정읍에서 2024년 11월 28일부터 12월 1일까지")
    assert res.status == "submitted" and not res.revisions


def test_AI가_이미_물어_답을_받은_지역은_다시_묻게_하지_않는다():
    """대화 골든 D-13: «2024년 대정읍 방어축제 기간이 11/28~12/1이 맞나요?»에 날짜로 답했는데,
    대정읍을 사용자가 말하지 않았다고 점검이 막아 «대정읍이 맞나요?»를 한 번 더 물었음."""
    client = FakeClient(
        reply(_ask_use("어느 해인가요?", ("2024년", "2023년"))),
        reply(
            _ask_use("2024년 대정읍 방어축제 기간이 11월 28일~12월 1일이 맞나요?", ("맞아요", "아니요"), 1)
        ),
        reply(use("plan_check", PLAN, 2)),
        reply(use("submit_plan", PLAN, 3)),
    )
    s = _said(client)
    assert s.start("방어축제 효과 있었어?").status == "ask_user"
    assert s.answer("2024년").status == "ask_user"
    res = s.answer("11월 28일부터 12월 1일")
    assert res.status == "submitted" and not res.revisions


def test_고르지_않은_선택지의_지역은_확인된_것으로_보지_않는다():
    client = FakeClient(
        reply(_ask_use("어디였나요?", ("대정읍", "한림읍"))),
        reply(use("plan_check", PLAN, 1)),  # 사용자는 «한림이었어»라 답했는데 대정읍으로 세움
    )
    s = _said(client)
    s.start("2024.11.28~12.1 방어축제 효과 있었어?")
    res = s.answer("한림이었어")
    assert any(p.code == "SAID_REGION" for p in res.check.problems)


FAILURES = [
    ("AuthenticationError", "LLM_AUTH"),
    ("PermissionDeniedError", "LLM_AUTH"),
    ("APIConnectionError", "LLM_OFFLINE"),
    ("APITimeoutError", "LLM_OFFLINE"),
    ("RateLimitError", "LLM_RATE"),
    ("NotFoundError", "LLM_MODEL"),
    ("InternalServerError", "LLM_ERROR"),
    ("RuntimeError", "LLM_ERROR"),
]


@pytest.mark.parametrize(("name", "code"), FAILURES)
def test_AI_호출이_실패하면_까닭을_가른다(name, code):
    """전에는 키 오류 말고는 모두 «AI 없음»과 같은 코드였음 (2026-11-11 설계 점검 B3)."""
    err = type(name, (Exception,), {})("자세한 내용")
    res = session(FakeClient(err)).start("시험")
    assert res.status == "form_mode" and res.reason == code


def test_AI_호출이_실패하면_서버_창에_원문을_남긴다(caplog):
    """까닭 코드만 남기고 원문을 버려서, «이 키로는 고른 AI 모델을 쓸 수 없습니다»가 떴을 때 서버가 무엇이라
    답했는지 알 길이 없었음 (2026-11-16 사용자 제보). 화면 문장은 그대로, 원문은 기록으로만."""
    import logging

    body = {"error": {"type": "not_found_error", "message": "model: claude-x (key sk-ant-abcdef123456)"}}
    err = type("NotFoundError", (Exception,), {"status_code": 404, "body": body, "request_id": "req_1"})("x")
    with caplog.at_level(logging.WARNING, logger="oreum"):
        res = session(FakeClient(err)).start("시험")
    assert res.reason == "LLM_MODEL"
    line = "\n".join(r.getMessage() for r in caplog.records)
    for part in ("LLM_MODEL", "NotFoundError", "상태 404", "not_found_error", "model: claude-x", "req_1"):
        assert part in line, part
    assert "계획 세우기" in line and "모델" in line  # 어느 단계, 어느 모델이었는지
    assert "abcdef123456" not in line and "sk-…" in line  # 키처럼 보이는 글자는 가림


def test_실제_SDK의_오류_이름으로도_가른다():
    """가짜 이름이 아니라 설치된 SDK의 오류 클래스로 (하위 클래스 포함: 시간 초과는 연결 오류의 하위)."""
    import anthropic
    import openai

    from oreum.llm.providers import failure_code

    for sdk in (anthropic, openai):
        assert issubclass(sdk.APITimeoutError, sdk.APIConnectionError)
        for name, code in FAILURES[:7]:
            cls = getattr(sdk, name)
            assert failure_code(cls.__new__(cls)) == code, (sdk.__name__, name)


def test_폼으로_넘기는_까닭마다_화면_문장이_있다():
    """까닭 코드를 더하고 문장을 빠뜨리면 화면에 까닭 없이 «마치지 못해»만 나옴."""
    from typing import get_args

    from oreum.plan.loop import FormReason
    from oreum.report import messages as msg

    for code in get_args(FormReason):
        if code != "LLM_UNAVAILABLE":  # AI를 켜지 않은 것: 실패가 아님
            assert msg.plan_fail_text(code, seconds=60).strip(), code
            assert "입력 폼으로 이어가요" in msg.plan_fail_text(code, seconds=60)


def test_달_범위와_분기는_날짜라_가리지_않는다():
    """«7~8월», «3-5월», «1~2분기»의 앞 숫자가 [수치]로 가려져 AI가 «시작 달이 가려져 있다»며 되물었음
    (2026-11-17 추천 문구를 실제 AI로 돌리다 확인). 달·분기가 아닌 숫자는 그대로 가림."""
    from oreum.plan.mask import MASK, mask_numbers

    for kept in (
        "2026년 7~8월 추이",
        "2025년 3-5월 한림읍",
        "10~12월 방문객",
        "2025년 1~2분기",
        "2분기 매출",
    ):
        assert mask_numbers(kept) == kept
    assert mask_numbers("3~5월에 2억 들인 사업") == f"3~5월에 {MASK} 들인 사업"
    for hidden in ("예산 3~5억", "5분기", "3~5개월 동안", "13~14월"):
        assert MASK in mask_numbers(hidden), hidden


def test_숫자_뒤의_원도심은_금액_단위가_아니다():
    """처음 보는 시험셋 3의 T-08 «26.2.13~2.22 원도심 야시장»: «2.22 원»을 금액으로 읽어 종료일을 가렸고,
    AI가 «종료일이 가려져 있어»라며 되물었음 (2026-11-18). «원»으로 시작하는 낱말은 단위가 아님."""
    from oreum.plan.mask import MASK, mask_numbers

    for kept in (
        "중앙동·정방동·천지동 세군데서 26.2.13~2.22 원도심 야시장 같이 열었는데",
        "2026 원도심 야시장 방문인구",
        "2.13~2.22 원도심 축제",
        "2025 원주민 대상 사업",
        "24.11.28~12.1 원래 하던 축제",
        "26.2.22 원도심 야시장",
    ):
        assert mask_numbers(kept) == kept, kept
    # 금액은 지금처럼 단위까지 가림 (조사가 붙어도, 띄어 써도)
    for money, out in (
        ("예산 500원을 썼다", f"예산 {MASK}을 썼다"),
        ("예산 2억원이 들었다", f"예산 {MASK}이 들었다"),
        ("예산 3000 원도 안 됨", f"예산 {MASK}도 안 됨"),
        ("5천만원 지원", f"{MASK} 지원"),
        ("예산 500원인 사업", f"예산 {MASK}인 사업"),
    ):
        assert mask_numbers(money) == out, money
