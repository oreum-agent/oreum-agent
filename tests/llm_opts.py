"""LLM 실행기(시험셋·계획 골든·대화 골든)가 함께 쓰는 옵션 (2026-11-08 모델 비교).

--model / --effort 로 rules.yaml의 llm 설정을 이번 실행에만 바꾸고, --no-said-check 로 사용자 말 점검
(plan.notes.said_problems)을 끕니다. 기본값과 다르게 돌리면 보고서 이름에 꼬리표가 붙어 기본 보고서를
덮어쓰지 않습니다 (예: report2_v7_sonnet-5-5.md, report2_v7_high.md, report2_v7_nosaid.md).
"""

from __future__ import annotations

import argparse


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
