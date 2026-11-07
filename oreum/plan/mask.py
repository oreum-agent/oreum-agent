"""LLM에 보내기 전에 질문 속 숫자를 가립니다 (도구(API) 설계 3장 루프 규칙 1).

날짜·연도와 읍면동 이름 속 숫자(«이도2동»)만 남기고, 금액·인원 같은 나머지 숫자는 [수치]로 바꿉니다.
"""

from __future__ import annotations

import re

from oreum.data import refs

MASK = "[수치]"
# 날짜로 읽히는 모양: 2024.11.28 / 2024-11-28 / 2024년 11월 28일 / 11월 / 28일 / 2024년 / ~12.1 / ~17 / 3/1
# 두 자리 연도(«24년», «'24년», «23년12월», «24.7.20»)와 날짜 범위(«5월 24~25일», «24~25일»)도 날짜입니다.
# 전에는 이것들을 [수치]로 가려서 AI가 사용자가 말한 연도를 보지 못하고 «연도가 가려져 있다»며 되물었음
# (2026-11-07 처음 보는 시험셋: 계획 문항 18개 중 12개가 이것으로 실패).
DATE_PATTERNS = [
    r"'?(?<!\d)\d{2}\s*년(?:\s*\d{1,2}\s*월)?(?:\s*\d{1,2}\s*일)?",
    r"(?<![\d.,])\d{2}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2}(?![\d.]|\s*[억만천백원%])",
    r"(?<![\d.,])\d{1,2}\s*~\s*\d{1,2}\s*일",
    r"(?<![\d.,/])(?:1[0-2]|0?[1-9])\s*/\s*(?:3[01]|[12]\d|0?[1-9])(?![\d/])",
    r"\d{4}\s*[.\-/]\s*\d{1,2}(?:\s*[.\-/]\s*\d{1,2})?",
    r"\d{4}\s*년(?:\s*\d{1,2}\s*월)?(?:\s*\d{1,2}\s*일)?",
    r"\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?",
    r"\d{1,2}\s*일",
    r"(?<=~)\s*\d{1,2}(?:\s*[.\-/]\s*\d{1,2})?",
    r"(?<!\d)(?:19|20)\d{2}(?!\d)",
]
# 금액 단위(억·만·천·원)는 숫자와 함께 가립니다. 단위만 남아도 규모가 드러나기 때문입니다.
NUMBER = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?(?:\s*[억만천백]+(?:\s*원)?|\s*원)?")


def mask_numbers(text: str) -> str:
    keep: list[tuple[int, int]] = []
    for name in sorted(refs.emd()["emd_nm"], key=len, reverse=True):
        if any(c.isdigit() for c in name):
            keep += [m.span() for m in re.finditer(re.escape(name), text)]
    for pattern in DATE_PATTERNS:
        keep += [m.span() for m in re.finditer(pattern, text)]

    def kept(span: tuple[int, int]) -> bool:
        return any(a <= span[0] and span[1] <= b for a, b in keep)

    out, last = [], 0
    for m in NUMBER.finditer(text):
        if kept(m.span()):
            continue
        out += [text[last : m.start()], MASK]
        last = m.end()
    return "".join([*out, text[last:]])
