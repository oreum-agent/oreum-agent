"""설명 단계 — 가짜 클라이언트로 숫자 대조·인과 표현 차단·다시 쓰기·템플릿 대체를 시험합니다."""

import json
from types import SimpleNamespace as NS

import pytest

from oreum.llm.explain import Explanation, build_payload, check_numbers, explain
from oreum.rules import default_rules
from oreum.schema.results import AnomalyResult, EffectResult, PlaceboSummary, Pretrend, RainCheck

R = default_rules()
EFFECT = EffectResult(
    route="spatial", effect_pct=18.2, sign="+", z=3.1, p=0.024, n_placebo=40,
    placebo_z_summary=PlaceboSummary(max_abs=2.6, rank=1), pretrend=Pretrend(p=0.41, passed=True),
    rain=RainCheck(status="done", effect_pct_no_rain=17.5, rain_days_removed=1), verdict="strong",
    seed=20261120, placebo_z=[0.1, -0.4, 2.6],
)  # fmt: skip
ANOMALY = AnomalyResult(years=[2021, 2022, 2023], island_z=2.3, wording="도 전체는 예년보다 크게 높았습니다")
TEMPLATE = Explanation("템플릿 답", "템플릿 설명", [], [], "template")
Q = "2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나"


def reply(answer, detail="", limitations=(), stop="end_turn"):
    text = json.dumps(
        {"answer": answer, "detail": detail, "limitations": list(limitations)}, ensure_ascii=False
    )
    return NS(
        content=[NS(type="text", text=text)], stop_reason=stop, usage=NS(input_tokens=50, output_tokens=30)
    )


class Fake:
    def __init__(self, *responses):
        self.responses, self.requests, self.messages = list(responses), [], self

    def create(self, **kw):
        self.requests.append(kw)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_보내는_값에는_가짜_사건_분포와_계열이_없다():
    payload = build_payload(Q, EFFECT)
    assert "placebo_z" not in payload["effect"] and payload["effect"]["p"] == 0.024
    assert set(payload) == {"question", "effect"}


def test_숫자가_결과와_맞으면_AI_문장을_쓴다():
    answer = "근거 강함: 대정읍 방문인구는 비교 지역보다 18.2% 더 늘었습니다."
    detail = "가짜 사건 40개 가운데 1위였고, 우연히 이만큼 다를 가능성은 2.4%입니다."
    client = Fake(reply(answer, detail))
    ex = explain(client, R, build_payload(Q, EFFECT), TEMPLATE)
    assert ex.source == "llm" and "18.2%" in ex.answer
    assert {n.kind for n in ex.numbers} >= {"pct", "scalar", "rank", "p"}
    req = client.requests[0]
    assert req["output_config"]["format"]["type"] == "json_schema" and "temperature" not in req
    assert ex.llm_calls[0].stage == "explain"


def test_결과에_없는_숫자는_다시_쓰게_하고_고치면_받는다():
    client = Fake(reply("방문인구가 25% 늘었습니다."), reply("방문인구가 비교 지역보다 18.2% 더 늘었습니다."))
    ex = explain(client, R, build_payload(Q, EFFECT), TEMPLATE)
    assert ex.source == "llm" and len(ex.llm_calls) == 2
    assert "결과에 없는 숫자 25" in client.requests[1]["messages"][0]["content"]


def test_두_번_다_틀리면_템플릿():
    client = Fake(reply("25% 늘었습니다."), reply("30% 늘었습니다."))
    ex = explain(client, R, build_payload(Q, EFFECT), TEMPLATE)
    assert ex.source == "template" and ex.reason == "LLM_CHECK_FAILED" and ex.answer == "템플릿 답"


def test_도_전체에서는_원인을_단정하는_표현을_막는다():
    payload = build_payload("2024 여름 도 전체 관광 캠페인 뒤 방문객", anomaly=ANOMALY)
    client = Fake(
        reply("캠페인 덕분에 방문객이 늘었습니다."),
        reply("도 전체 방문객은 예년보다 크게 높았습니다 (z 2.3)."),
    )
    ex = explain(client, R, payload, TEMPLATE)
    assert ex.source == "llm" and "덕분" not in ex.answer
    assert "원인을 단정하는 표현" in client.requests[1]["messages"][0]["content"]


@pytest.mark.parametrize(
    ("client", "reason"),
    [
        (None, "LLM_UNAVAILABLE"),
        (Fake(RuntimeError("연결 끊김")), "LLM_UNAVAILABLE"),
        (Fake(reply("x", stop="refusal")), "LLM_REFUSAL"),
    ],
)
def test_AI를_쓸_수_없으면_템플릿(client, reason):
    ex = explain(client, R, build_payload(Q, EFFECT), TEMPLATE)
    assert ex.source == "template" and ex.reason == reason


def test_질문에_있던_날짜는_허용한다():
    numbers, bad = check_numbers(
        "2024년 11월 28일부터 4일 동안 18.2% 늘었습니다.", build_payload(Q, EFFECT), Q
    )
    assert bad == ["4"]  # 4일은 질문에도 결과에도 없음
    numbers, bad = check_numbers("2024.11.28~12.1에 18.2% 늘었습니다.", build_payload(Q, EFFECT), Q)
    assert bad == [] and [n.kind for n in numbers] == ["pct"]


def test_결과_반올림과_백분율_표기를_받아_준다():
    payload = build_payload(Q, EFFECT)
    for text in ("18% 늘었습니다", "p = 0.02", "가능성 2.4%", "z는 3.1", "가짜 사건 40개"):
        assert check_numbers(text, payload, "")[1] == [], text


def test_목록의_개수도_결과에_있는_숫자로_친다():
    """«비교 지역 5곳»의 5는 결과 JSON에 숫자로는 없지만 비교 지역 목록의 개수 (2026-11-04 실제 사례)."""
    from oreum.schema.results import ComparisonRegion

    regions = [ComparisonRegion(emd_cd=f"5013{i:04d}", emd_nm=f"동{i}", corr=0.9) for i in range(5)]
    payload = build_payload(Q, EFFECT.model_copy(update={"comparison": regions}))
    assert check_numbers("비교 지역은 5곳이며 18.2% 더 늘었습니다.", payload, Q)[1] == []
    assert check_numbers("비교 지역은 7곳입니다.", payload, Q)[1] == ["7"]
