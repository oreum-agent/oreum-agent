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
    # 달 범위 «7~8월», «3-5월»과 분기 «2분기», «1~2분기»: 앞 숫자가 가려져 AI가 «시작 달이 가려져 있다»며
    # 되물었음 (2026-11-17 추천 문구를 실제 AI로 돌리다 확인). 13월·5분기는 날짜가 아니라 그대로 가림
    r"(?<![\d.,])(?:1[0-2]|0?[1-9])\s*[~∼〜–—-]\s*(?:1[0-2]|0?[1-9])\s*월",
    r"(?<![\d.,])[1-4]\s*(?:[~∼〜–—-]\s*[1-4]\s*)?분기",
    r"\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?",
    r"\d{1,2}\s*일",
    r"(?<=~)\s*\d{1,2}(?:\s*[.\-/]\s*\d{1,2})?",
    r"(?<!\d)(?:19|20)\d{2}(?!\d)",
]
# 연도 없는 «월.일» 범위: «10.5~10.9», «5.3-5.5», «10.5.~10.9.», «10. 5 ~ 10. 9», «10.5일~10.9일»,
# «10.5(토)~10.9(수)», «10.5부터 10.9까지», «9.14~18». 전에는 금액처럼 가려 AI가 «시작일이 가려져 있어»라고
# 되묻고, 가린 글이 보고서 제목(«탐라문화제([수치]~10.9)»)으로도 쓰였음 (2026-11-16 실제 AI 20명분).
# 날짜가 아닌 소수는 계속 가립니다: 홀로 선 «10.5», 단위가 붙은 «3.5~4.5%»·«1.5~2.5억», 13월·32일.
_MD = r"(?:1[0-2]|0?[1-9])\s*\.\s*(?:3[01]|[12]\d|0?[1-9])(?!\d)"
_MD_TAIL = r"(?:\s*\.(?!\s*\d))?(?:\s*일)?(?:\s*\([월화수목금토일]\))?"
_MD_SEP = r"\s*(?:[~∼〜–—-]|부터)\s*"
_NOT_UNIT = r"(?!\s*(?:[억%배]|[만천백]+\s*[원명]|[만천백원명](?![가-힣])|퍼센트))"
MD_RANGE = rf"(?<![\d.,]){_MD}{_MD_TAIL}{_MD_SEP}{_MD}{_NOT_UNIT}{_MD_TAIL}"
# «월.일~일» («9.14~18»): 뒤 날이 앞 날보다 클 때만 날짜로 봅니다 («3.5~4»는 소수 범위)
_MD_SHORT = re.compile(
    rf"(?<![\d.,])(?:1[0-2]|0?[1-9])\s*\.\s*(3[01]|[12]\d|0?[1-9]){_MD_TAIL}\s*[~∼〜]\s*"
    rf"(3[01]|[12]\d|0?[1-9])(?![\d.]){_NOT_UNIT}"
)
DATE_PATTERNS.append(MD_RANGE)  # «날짜를 말했는가»(plan.notes)도 같은 목록을 씀
# 금액 단위(억·만·천·원)는 숫자와 함께 가립니다. 단위만 남아도 규모가 드러나기 때문입니다.
NUMBER = re.compile(r"(\d(?:[\d,]*\d)?(?:\.\d+)?)(?:\s*[억만천백]+(?:\s*원)?|\s*원)?")


def md_spans(text: str) -> list[tuple[int, int]]:
    """연도 없는 «월.일» 범위가 차지한 자리."""
    spans = [m.span() for m in re.finditer(MD_RANGE, text)]
    spans += [m.span() for m in _MD_SHORT.finditer(text) if int(m.group(2)) > int(m.group(1))]
    return spans


def mask_numbers(text: str) -> str:
    keep: list[tuple[int, int]] = []
    for name in sorted(refs.emd()["emd_nm"], key=len, reverse=True):
        if any(c.isdigit() for c in name):
            keep += [m.span() for m in re.finditer(re.escape(name), text)]
    for pattern in DATE_PATTERNS:
        keep += [m.span() for m in re.finditer(pattern, text)]
    # «월.일» 범위는 단위가 아닌 것을 이미 확인했으므로 숫자 자리만 봅니다 («10.9 만에»의 «만»은 단위가 아님)
    dates = md_spans(text)

    def kept(span: tuple[int, int], spans: list[tuple[int, int]] = keep) -> bool:
        return any(a <= span[0] and span[1] <= b for a, b in spans)

    out, last = [], 0
    for m in NUMBER.finditer(text):
        if kept(m.span()) or kept(m.span(1), dates):
            continue
        out += [text[last : m.start()], MASK]
        last = m.end()
    return "".join([*out, text[last:]])
