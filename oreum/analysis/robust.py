"""다르게 해 봐도 같은가 (민감도). 판정 규칙은 그대로 두고 입력만 조금 바꿔 다시 판정합니다.

- 비교 지역을 하나씩 빼고: 결과가 특정 지역 하나에 기대고 있지 않은지
- 사건 기간을 하루씩 바꿔서: 시작·끝 날짜를 조금 달리 잡아도 판정이 유지되는지

일 단위 효과 판정(한 곳·여러 곳 동시)에만 씁니다. 시차 시행·월 단위는 바꿀 손잡이가 달라 하지 않습니다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta

import pandas as pd

from oreum.analysis.effect import EffectInputError, Event, estimate_effect, falsify
from oreum.rules import Rules
from oreum.schema.results import EffectResult

MAX_DROP = 5  # 빼 볼 비교 지역 수 (가장 비슷한 순)


@dataclass(frozen=True)
class Variant:
    label: str
    verdict: str | None  # 계산할 수 없으면 None
    effect_pct: float | None


def robustness(
    panel: pd.DataFrame, event: Event, base: EffectResult, rules: Rules, rain: pd.DataFrame | None = None
) -> list[Variant]:
    """기본 판정과 견줄 변형들. 기본이 판단 불가면 빈 목록 (견줄 판정이 없음)."""
    if base.verdict == "undecidable":
        return []
    names = {c.emd_cd: c.emd_nm for c in base.comparison}
    jobs: list[tuple[str, pd.DataFrame, Event]] = []
    for code in list(names)[:MAX_DROP]:
        jobs.append((f"비교 지역에서 {names[code]} 빼고", panel[panel["emd_cd"] != code], event))
    day = timedelta(days=1)
    jobs.append(("하루 일찍 시작", panel, replace(event, start=event.start - day)))
    jobs.append(("하루 더 길게", panel, replace(event, end=event.end + day)))
    if event.end > event.start:
        jobs.append(("하루 늦게 시작", panel, replace(event, start=event.start + day)))
    out = []
    for label, p, ev in jobs:
        try:
            r = falsify(p, estimate_effect(p, ev, rules), rules, rain)
        except EffectInputError:
            out.append(Variant(label, None, None))
            continue
        out.append(Variant(label, r.verdict, r.effect_pct))
    return out


def agreement(base: EffectResult, variants: list[Variant]) -> tuple[int, int]:
    """(기본 판정과 같은 변형 수, 계산한 변형 수)."""
    done = [v for v in variants if v.verdict is not None]
    return sum(v.verdict == base.verdict for v in done), len(done)
