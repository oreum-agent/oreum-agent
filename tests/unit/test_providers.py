"""LLM 어댑터 — OpenAI(Responses API) 쪽을 가짜 클라이언트로 시험합니다. Anthropic 쪽은 test_plan_loop.py."""

import json
from datetime import date
from types import SimpleNamespace as NS

from oreum.llm import default_model, provider_of
from oreum.llm.explain import Explanation, build_payload, explain
from oreum.plan.loop import PLAN_SCHEMA, PlanSession
from oreum.rules import default_rules
from oreum.schema.results import EffectResult, PlaceboSummary, Pretrend, RainCheck

R = default_rules()
RO = R.model_copy(update={"llm": R.llm.model_copy(update={"model": "gpt-6-luna"})})
TODAY = date(2026, 11, 4)
FULL_HUB = (date(2019, 1, 1), date(2026, 7, 31))
PLAN = {
    "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
    "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
}  # fmt: skip


def call(name, args, i=0):
    return NS(
        type="function_call",
        call_id=f"call_{name}_{i}",
        name=name,
        arguments=json.dumps(args, ensure_ascii=False),
    )


def resp(*items, status="completed", text=None):
    return NS(
        output=list(items), status=status, output_text=text, usage=NS(input_tokens=80, output_tokens=20)
    )


class FakeOpenAI:
    def __init__(self, *responses):
        self.items, self.requests = list(responses), []
        self.responses = self

    def create(self, **kw):
        self.requests.append({**kw, "input": list(kw["input"])})
        r = self.items.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_모델_이름으로_회사를_고른다():
    assert provider_of("claude-haiku-5-5") == "anthropic" and provider_of("gpt-6-luna") == "openai"
    assert provider_of("gpt-unknown") == "openai"


def test_OpenAI로_계획을_세운다():
    client = FakeOpenAI(
        resp(NS(type="reasoning", id="rs_1"), call("search_spec", {"query": "방문객", "source": "any"})),
        resp(call("plan_check", PLAN)),
        resp(call("submit_plan", PLAN)),
    )
    res = PlanSession(client, RO, today=TODAY, hub_coverage=FULL_HUB).start(
        "2024.11.28~12.1 대정읍 방어축제 뒤 방문객"
    )
    assert res.status == "submitted" and res.check.ok and res.draft.targets[0].emd_cd == "50130250"
    first = client.requests[0]
    assert first["model"] == "gpt-6-luna" and first["reasoning"] == {"effort": R.llm.effort}
    assert first["input"][0]["role"] == "system" and "질문:" in first["input"][1]["content"]
    tool = first["tools"][1]
    assert tool["type"] == "function" and tool["strict"] and tool["parameters"] == PLAN_SCHEMA
    second = client.requests[1]["input"]
    assert any(getattr(x, "type", None) == "reasoning" for x in second)  # 추론 항목을 그대로 돌려줌
    out = second[-1]
    assert out["type"] == "function_call_output" and out["call_id"] == "call_search_spec_0"
    assert res.llm_calls[0].input_tokens == 80


def test_OpenAI_되묻기와_답():
    client = FakeOpenAI(
        resp(call("ask_user", {"question": "어느 해인가요?", "options": ["2024년", "2025년"]})),
        resp(call("submit_plan", PLAN)),
    )
    # OpenAI 연결(되묻기→답→제출)만 보는 시험이라 사용자 말 점검은 끔: «2024년»만 답했는데 행사 날짜를
    # 정한 계획이라 점검이 막는 것이 맞음 (그 동작은 test_plan_loop의 사용자 말 시험에서 봄)
    s = PlanSession(client, RO, today=TODAY, hub_coverage=FULL_HUB, said_check=False)
    assert s.start("방어축제 효과 있었어?").status == "ask_user"
    assert s.answer("2024년").status == "submitted"
    last = client.requests[1]["input"][-1]
    assert last["type"] == "function_call_output" and "2024년" in last["output"]


def test_OpenAI_오류는_앞에_표시해_돌려준다():
    wrong = {**PLAN, "targets": [{"emd_nm": "함덕리", "start": "2024-11-28", "end": "2024-12-01"}]}
    client = FakeOpenAI(resp(call("plan_check", wrong)), resp(call("submit_plan", PLAN)))
    PlanSession(client, RO, today=TODAY, hub_coverage=FULL_HUB).start("시험")
    assert client.requests[1]["input"][-1]["output"].startswith("오류:")


def test_OpenAI_토큰_초과와_거절은_폼_모드():
    refused = resp(NS(type="message", content=[NS(type="refusal", refusal="거절")]))
    for r, reason in [(resp(status="incomplete"), "LLM_MAX_TOKENS"), (refused, "LLM_REFUSAL")]:
        res = PlanSession(FakeOpenAI(r), RO, today=TODAY, hub_coverage=FULL_HUB).start("시험")
        assert res.reason == reason


def test_OpenAI_인증_오류는_키_문제로():
    class AuthenticationError(Exception):
        pass

    res = PlanSession(FakeOpenAI(AuthenticationError("x")), RO, today=TODAY, hub_coverage=FULL_HUB).start(
        "시험"
    )
    assert res.reason == "LLM_AUTH"


def test_OpenAI로_설명_문장():
    effect = EffectResult(
        route="spatial", effect_pct=18.2, sign="+", z=3.1, p=0.024, n_placebo=40,
        placebo_z_summary=PlaceboSummary(max_abs=2.6, rank=1), pretrend=Pretrend(p=0.41, passed=True),
        rain=RainCheck(status="no_rain_days"), verdict="strong", seed=1,
    )  # fmt: skip
    body = json.dumps({"answer": "{verdict}: 비교 지역보다 {effect} {direction}습니다.", "detail": ""})
    client = FakeOpenAI(resp(text=body))
    ex = explain(client, RO, build_payload("질문", effect), Explanation("t", "", [], [], "template"))
    assert ex.source == "llm" and "18.2%" in ex.answer
    fmt = client.requests[0]["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] and fmt["name"] == "explanation"


def test_키가_있는_회사의_모델을_기본으로(monkeypatch):
    keys = {"OPENAI_API_KEY": "x"}
    monkeypatch.setattr("oreum.llm.read_env", lambda name: keys.get(name))
    assert default_model("claude-haiku-5-5") == "gpt-6-luna"
    keys["ANTHROPIC_API_KEY"] = "y"
    assert default_model("claude-haiku-5-5") == "claude-haiku-5-5"
    keys.clear()
    assert default_model("claude-haiku-5-5") == "claude-haiku-5-5"
