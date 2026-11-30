"""LLM 실행기(시험셋·계획 골든·대화 골든)가 함께 쓰는 옵션 (2026-11-08 모델 비교).

--model / --effort 로 rules.yaml의 llm 설정을 이번 실행에만 바꾸고, --no-said-check 로 사용자 말 점검
(plan.notes.said_problems)을 끕니다. 기본값과 다르게 돌리면 보고서 이름에 꼬리표가 붙어 기본 보고서를
덮어쓰지 않습니다 (예: report2_v7_sonnet-5-5.md, report2_v7_high.md, report2_v7_nosaid.md).
"""

from __future__ import annotations

import argparse
import sys


def add(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--model", help="이번 실행만 쓸 모델 (예: claude-sonnet-5-5)")
    ap.add_argument("--effort", choices=["low", "medium", "high"], help="이번 실행만 쓸 effort")
    ap.add_argument("--no-said-check", action="store_true", help="사용자 말 점검을 끄고 돌림 (비교용)")


def apply(rules, args) -> tuple[object, str]:
    """(바꾼 rules, 보고서 꼬리표). 꼬리표는 기본 설정이면 빈 문자열."""
    update, tag = {}, ""
    if args.model and args.model != rules.llm.model:
        update["model"] = args.model
        tag += "_" + args.model.removeprefix("claude-")
    if args.effort and args.effort != rules.llm.effort:
        update["effort"] = args.effort
        tag += f"_{args.effort}"
    if args.no_said_check:
        tag += "_nosaid"
    if update:
        rules = rules.model_copy(update={"llm": rules.llm.model_copy(update=update)})
    return rules, tag


def client(rules):
    """rules.llm.model을 만든 회사의 클라이언트. 키가 없으면 어느 키가 없는지 알리고 끝냅니다.

    전에는 실행기가 늘 Anthropic 클라이언트를 만들어, --model에 GPT를 주면 첫 호출에서 실패했음
    (2026-11-11 OpenAI 경로를 처음 실제로 돌리다 확인. 앱은 provider_of로 골라 문제없었음).
    """
    from oreum.llm import KEY_OF, make_client, provider_of

    provider = provider_of(rules.llm.model)
    got = make_client(provider)
    if got is None:
        sys.exit(f".env에 {KEY_OF[provider]}가 없습니다")
    return got
