"""LLM 회사별 어댑터 — Anthropic(Claude)과 OpenAI를 같은 모양으로 씁니다.

계획 루프와 설명 단계는 이 모듈의 Conversation·structured()만 부릅니다. 회사마다 다른 것:
- 대화 기록: Anthropic은 messages(assistant 블록 + user tool_result), OpenAI는 Responses API의 input 목록
  (response.output을 그대로 이어 붙여 추론 항목까지 돌려줌 + function_call_output)
- 도구 정의: Anthropic {name, description, input_schema, strict}, OpenAI {type: function, name, description,
  parameters, strict}. 스키마는 같은 것을 씁니다 (strict용: 모든 필드 required, additionalProperties false)
- 구조화 출력: Anthropic output_config.format, OpenAI text.format
- 끝난 이유: Anthropic stop_reason, OpenAI status·incomplete_details·refusal
판정은 LLM과 무관하므로 어느 회사를 쓰든 판정 결과는 같습니다.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

Provider = Literal["anthropic", "openai"]
Stop = Literal["tool_use", "end_turn", "refusal", "max_tokens"]
OPENAI_MIN_OUTPUT = 4000  # OpenAI는 max_output_tokens에 추론 토큰까지 들어가므로 여유를 둠


@dataclass(frozen=True)
class ToolUse:
    id: str
    name: str
    input: dict


@dataclass
class Step:
    stop: Stop
    uses: list[ToolUse] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


log = logging.getLogger("oreum")  # 오류 원문은 «오름 서버» 창에 (화면에는 한국어 까닭만)


class AuthError(Exception):
    """키가 틀림 (설정 화면으로 안내)."""


def _is_auth(e: Exception) -> bool:
    return type(e).__name__ in ("AuthenticationError", "PermissionDeniedError")


# AI 호출이 실패한 까닭 (화면 문장은 oreum.report.messages의 PLAN_FAIL·EXPLAIN_FAIL).
# 두 회사 SDK의 오류 클래스 이름이 같아 이름으로 가름 (SDK를 불러오지 않아도 됨). 오류 원문은 쓰지 않음
_FAILURES = {
    "AuthError": "LLM_AUTH",
    "AuthenticationError": "LLM_AUTH",
    "PermissionDeniedError": "LLM_AUTH",
    "APIConnectionError": "LLM_OFFLINE",  # 시간 초과(APITimeoutError)는 이것의 하위 클래스
    "APITimeoutError": "LLM_OFFLINE",
    "RateLimitError": "LLM_RATE",  # 한도 초과. OpenAI는 잔액 부족도 이것으로 옴
    "NotFoundError": "LLM_MODEL",  # 이 키로 쓸 수 없는 모델
}


_KEY_LIKE = re.compile(r"sk-[A-Za-z0-9_\-]{4,}")


def failure_detail(e: Exception) -> str:
    """오류 원문 한 줄 (서버 창 기록용): 오류 이름, 응답 상태 번호, 서버가 준 종류·문장, 요청 번호.

    화면에는 내지 않습니다 (영어 원문). 키처럼 보이는 글자는 가립니다.
    """
    parts = [type(e).__name__]
    if status := getattr(e, "status_code", None):
        parts.append(f"상태 {status}")
    body = getattr(e, "body", None)
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        parts += [str(err[k]) for k in ("type", "code", "message") if err.get(k)]
    elif str(e):
        parts.append(str(e)[:300])
    if rid := getattr(e, "request_id", None):
        parts.append(f"request {rid}")
    return _KEY_LIKE.sub("sk-…", " | ".join(parts))


def failure_code(e: Exception, where: str = "") -> str:
    """오류 → 까닭 코드. 모르는 오류는 LLM_ERROR (AI를 켜지 않은 LLM_UNAVAILABLE과 구분).

    원문은 «오름 서버» 창에 한 줄 남깁니다. 전에는 코드만 남기고 버려서, «이 키로는 고른 AI 모델을 쓸 수
    없습니다»가 떴을 때 서버가 무엇이라 답했는지 알 길이 없었음 (2026-11-16 사용자 제보: 키도 모델도 맞는데
    한 번 뜨고, «새 질문» 뒤에는 됨).
    """
    code = next((_FAILURES[c.__name__] for c in type(e).__mro__ if c.__name__ in _FAILURES), "LLM_ERROR")
    log.warning("AI 호출 실패 [%s] %s: %s", code, where, failure_detail(e))
    return code


class AnthropicConversation:
    def __init__(self, client: Any, model: str, effort: str, max_tokens: int, system: str, tools: list[dict]):
        self.client, self.model, self.effort, self.max_tokens = client, model, effort, max_tokens
        self.system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        self.tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["schema"], "strict": True}
            for t in tools
        ]
        if self.tools:
            self.tools[-1] = {
                **self.tools[-1],
                "cache_control": {"type": "ephemeral"},
            }  # system + 도구까지 캐시
        self.messages: list[dict] = []

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def add_results(self, results: list[tuple[str, str, bool]]) -> None:
        blocks = []
        for tool_id, content, is_error in results:
            b = {"type": "tool_result", "tool_use_id": tool_id, "content": content}
            if is_error:
                b["is_error"] = True
            blocks.append(b)
        self.messages.append({"role": "user", "content": blocks})

    def send(self) -> Step:
        try:
            r = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=self.system,
                tools=self.tools,
                messages=self.messages,
                output_config={"effort": self.effort},
            )
        except Exception as e:
            if _is_auth(e):
                raise AuthError(failure_detail(e)) from None
            raise
        self.messages.append(
            {"role": "assistant", "content": r.content}
        )  # 앞 대화는 고치지 않음 (생각 블록 유지)
        uses = [
            ToolUse(b.id, b.name, dict(b.input)) for b in r.content if getattr(b, "type", "") == "tool_use"
        ]
        stop = (
            r.stop_reason
            if r.stop_reason in ("refusal", "max_tokens")
            else ("tool_use" if uses else "end_turn")
        )
        usage = getattr(r, "usage", None)
        return Step(
            stop, uses, getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0
        )


class OpenAIConversation:
    def __init__(self, client: Any, model: str, effort: str, max_tokens: int, system: str, tools: list[dict]):
        self.client, self.model, self.effort = client, model, effort
        self.max_tokens = max(max_tokens, OPENAI_MIN_OUTPUT)
        self.tools = [
            {
                "type": "function",
                "name": t["name"],
                "description": t["description"],
                "parameters": t["schema"],
                "strict": True,
            }
            for t in tools
        ]
        self.input: list[Any] = [{"role": "system", "content": system}]

    def add_user(self, text: str) -> None:
        self.input.append({"role": "user", "content": text})

    def add_results(self, results: list[tuple[str, str, bool]]) -> None:
        for call_id, content, is_error in results:
            out = f"오류: {content}" if is_error else content
            self.input.append({"type": "function_call_output", "call_id": call_id, "output": out})

    def send(self) -> Step:
        try:
            r = self.client.responses.create(
                model=self.model,
                input=self.input,
                tools=self.tools,
                reasoning={"effort": self.effort},
                max_output_tokens=self.max_tokens,
            )
        except Exception as e:
            if _is_auth(e):
                raise AuthError(failure_detail(e)) from None
            raise
        self.input += list(r.output)  # 함수 호출과 추론 항목을 그대로 돌려줘야 함
        usage = getattr(r, "usage", None)
        tokens = (getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)
        if getattr(r, "status", "") == "incomplete":
            return Step("max_tokens", [], *tokens)
        if _openai_refused(r):
            return Step("refusal", [], *tokens)
        uses = [
            ToolUse(i.call_id, i.name, json.loads(i.arguments))
            for i in r.output
            if getattr(i, "type", "") == "function_call"
        ]
        return Step("tool_use" if uses else "end_turn", uses, *tokens)


def _openai_refused(r: Any) -> bool:
    for item in getattr(r, "output", []):
        content = getattr(item, "content", [])
        if getattr(item, "type", "") == "message" and any(
            getattr(c, "type", "") == "refusal" for c in content
        ):
            return True
    return False


def conversation(
    provider: Provider, client: Any, model: str, effort: str, max_tokens: int, system: str, tools: list[dict]
):
    cls = AnthropicConversation if provider == "anthropic" else OpenAIConversation
    return cls(client, model, effort, max_tokens, system, tools)


@dataclass
class Structured:
    """구조화 출력 한 번의 결과. data가 None이면 stop을 보고 이유를 정합니다."""

    data: dict | None
    stop: Stop
    input_tokens: int = 0
    output_tokens: int = 0


def structured(
    provider: Provider,
    client: Any,
    model: str,
    effort: str,
    max_tokens: int,
    system: str,
    user: str,
    schema: dict,
    name: str,
) -> Structured:
    """JSON 스키마에 맞는 답 하나 (설명 단계). 형식이 깨지면 data=None, stop=end_turn."""
    if provider == "anthropic":
        r = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        usage = getattr(r, "usage", None)
        tokens = (getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)
        if r.stop_reason in ("refusal", "max_tokens"):
            return Structured(None, r.stop_reason, *tokens)
        text = next((b.text for b in r.content if getattr(b, "type", "") == "text"), None)
    else:
        r = client.responses.create(
            model=model,
            input=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            reasoning={"effort": effort},
            max_output_tokens=max(max_tokens, OPENAI_MIN_OUTPUT),
            text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
        )
        usage = getattr(r, "usage", None)
        tokens = (getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)
        if getattr(r, "status", "") == "incomplete":
            return Structured(None, "max_tokens", *tokens)
        if _openai_refused(r):
            return Structured(None, "refusal", *tokens)
        text = getattr(r, "output_text", None)
    try:
        return (
            Structured(json.loads(text), "end_turn", *tokens)
            if text
            else Structured(None, "end_turn", *tokens)
        )
    except json.JSONDecodeError:
        return Structured(None, "end_turn", *tokens)
