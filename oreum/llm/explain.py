"""설명 단계 — 판정 결과를 LLM이 문장으로 씁니다 (프롬프트 설계 4장, 도구(API) 설계 4장).

- 보내는 것: 가린 질문 + gate(llm)를 통과한 결과 JSON(스칼라만). 계열·원본 값은 보내지 않습니다.
- 받는 것: 구조화 출력 {answer, detail, limitations}.
- 검사(파이썬): 문장 속 모든 숫자가 결과 JSON·질문에 있는지(반올림 허용),
  도 전체(이례성)이면 인과 표현이 없는지.
  어긋나면 무엇이 문제였는지 한 줄을 붙여 1회 다시 요청하고, 또 어긋나거나 API를 쓸 수 없으면 템플릿 문장.
문장 속 숫자는 결과의 어느 값인지로 종류(pct·p·z·rank …)를 정해 보고서의 반출 점검에 넘깁니다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from oreum.gate import gate_llm, strip_for_llm
from oreum.llm import load_prompt
from oreum.rules import Rules
from oreum.schema.artifacts import Number
from oreum.schema.run import LlmCall

EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "detail": {"type": "string"},
        "limitations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["answer", "detail", "limitations"],
    "additionalProperties": False,
}
EXPLAIN_MAX_TOKENS = 1000  # 프롬프트 설계 7장
EXPLAIN_EFFORT = "low"
CAUSAL = re.compile(r"덕분|효과로|때문에\s*(늘|줄|증가|감소)|영향으로|기여")
NUMBER = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")
KIND_OF_KEY = {
    "effect_pct": "pct", "effect_pct_no_rain": "pct", "total_growth_pct": "growth", "p": "p", "z": "z",
    "island_z": "z", "max_abs": "z", "rank": "rank", "value": "rank", "of": "scalar", "n_placebo": "scalar",
}  # fmt: skip


@dataclass
class Explanation:
    answer: str
    detail: str
    limitations: list[str]
    numbers: list[Number]
    source: str  # llm | template
    reason: str | None = None  # 템플릿으로 간 이유
    llm_calls: list[LlmCall] = field(default_factory=list)

    @property
    def texts(self) -> list[str]:
        return [t for t in (self.answer, self.detail) if t]


def _scalars(obj: Any, key: str = "") -> list[tuple[str, float]]:
    """JSON 안의 모든 숫자 (키 이름, 값)."""
    if isinstance(obj, bool):
        return []
    if isinstance(obj, int | float):
        return [(key, float(obj))]
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in _scalars(v, k)]
    if isinstance(obj, list):
        return [x for v in obj for x in _scalars(v, key)]
    return []


def _matches(x: float, v: float) -> bool:
    """문장 속 숫자 x가 결과 값 v를 반올림·부호 생략·%로 옮긴 것인지."""
    for cand in (v, abs(v), v * 100, abs(v) * 100):
        for nd in (0, 1, 2, 3, 4):
            if abs(round(cand, nd) - x) < 10 ** (-nd) / 2 + 1e-9:
                return True
    return False


def check_numbers(text: str, payload: dict, question: str) -> tuple[list[Number], list[str]]:
    """문장 속 숫자 → (종류를 붙인 숫자, 결과에 없는 숫자). 질문에 있던 숫자(날짜 등)는 허용."""
    allowed = _scalars(payload)
    # 질문 속 숫자는 날짜를 쪼갠 조각(2024, 11, 28)까지 허용합니다 («2024.11.28»은 소수처럼 읽히므로)
    asked = {float(n) for n in re.findall(r"\d+", question)} | {
        float(n.replace(",", "")) for n in NUMBER.findall(question)
    }
    found, bad = [], []
    for raw in NUMBER.findall(text):
        x = float(raw.replace(",", ""))
        hit = next((k for k, v in allowed if _matches(abs(x), v)), None)
        if hit is not None:
            found.append(Number(value=x, kind=KIND_OF_KEY.get(hit, "scalar")))
        elif x in asked or abs(x) in asked:
            continue
        else:
            bad.append(raw)
    return found, bad


def build_payload(question: str, effect=None, status=None, anomaly=None) -> dict:
    """설명 단계에 보낼 값 (화이트리스트로 떼어냄). 결과 객체의 계열은 여기서 빠집니다."""
    raw = {"question": question}
    for name, obj in (("effect", effect), ("status", status), ("anomaly", anomaly)):
        if obj is not None:
            raw[name] = obj.model_dump(mode="json")
    return strip_for_llm(raw)


def _ask(client: Any, rules: Rules, payload: dict, feedback: str | None):
    user = "결과 JSON:\n" + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    if feedback:
        user += f"\n\n앞 답변의 문제: {feedback} 결과 JSON의 숫자만 써서 다시 써 주세요."
    return client.messages.create(
        model=rules.llm.model,
        max_tokens=EXPLAIN_MAX_TOKENS,
        system=[
            {
                "type": "text",
                "text": load_prompt(rules.llm.explain_prompt),
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user}],
        output_config={"effort": EXPLAIN_EFFORT, "format": {"type": "json_schema", "schema": EXPLAIN_SCHEMA}},
    )


def explain(
    client: Any,
    rules: Rules,
    payload: dict,
    template: Explanation,
) -> Explanation:
    """LLM 설명. client가 없거나 실패하면 template를 그대로(이유를 달아) 돌려줍니다."""
    if client is None:
        return _fallback(template, "LLM_UNAVAILABLE", [])
    if not gate_llm(payload).passed:
        return _fallback(template, "LLM_WHITELIST", [])
    question = payload.get("question", "")
    calls: list[LlmCall] = []
    feedback = None
    for _ in range(2):  # 처음 + 다시 쓰기 1회
        try:
            response = _ask(client, rules, payload, feedback)
        except Exception:  # 연결·한도·인증 등 → 템플릿 (판정에는 영향 없음)
            return _fallback(template, "LLM_UNAVAILABLE", calls)
        usage = getattr(response, "usage", None)
        calls.append(
            LlmCall(
                stage="explain", model=rules.llm.model, prompt_version=rules.llm.explain_prompt,
                input_tokens=getattr(usage, "input_tokens", 0) or 0,
                output_tokens=getattr(usage, "output_tokens", 0) or 0,
            )
        )  # fmt: skip
        if response.stop_reason in ("refusal", "max_tokens"):
            return _fallback(template, "LLM_REFUSAL", calls)
        try:
            text = next(b.text for b in response.content if getattr(b, "type", "") == "text")
            out = json.loads(text)
        except (StopIteration, json.JSONDecodeError):
            feedback = "JSON 형식이 아닙니다."
            continue
        body = " ".join([out["answer"], out["detail"], *out["limitations"]])
        numbers, bad = check_numbers(body, payload, question)
        problems = []
        if bad:
            problems.append(f"결과에 없는 숫자 {', '.join(bad)}")
        if "anomaly" in payload and CAUSAL.search(body):
            problems.append("원인을 단정하는 표현(덕분에·효과로·때문에)")
        if not problems:
            return Explanation(
                out["answer"], out["detail"], list(out["limitations"]), numbers, "llm", None, calls
            )
        feedback = " / ".join(problems) + "."
    return _fallback(template, "LLM_CHECK_FAILED", calls)


def _fallback(template: Explanation, reason: str, calls: list[LlmCall]) -> Explanation:
    return Explanation(
        template.answer, template.detail, template.limitations, template.numbers, "template", reason, calls
    )
