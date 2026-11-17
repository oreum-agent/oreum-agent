"""반출 사전 점검 gate — 파일을 저장하기 직전(save)과 LLM에 보내기 직전(llm)에 부릅니다.

기준은 «제주빅데이터센터 데이터 반출 정책»(2026.09.01 개정)이고,
규칙과 근거의 대응은 노션 «도구(API) 설계» 2.7.
gate는 파일을 다시 읽지 않고 ArtifactBundle의 메타데이터(y_axis, series_kind, numbers 등)로만 판단합니다.
R등급 출처가 하나라도 있으면(bundle.grade == "R") 규칙을 적용하고, O등급만이면 제한이 없습니다.

| 규칙 | 막는 것 |
| --- | --- |
| G1_RAW_ROWS | 원본 행이 든 표 |
| G2_LEVEL_AS_TEXT | 수준값(합계·평균·건수)을 표·문장으로 내보냄. 수준값은 그림 안에서만 |
| G3_GROWTH_WITH_LEVEL | 증감률 계열(표·그림)과 수준값(그림·표·문장)이 한 묶음에 있음 |
| G4_SMALL_CELLS | 10 미만 칸이 남은 수준 그림·표, 10 미만 건수가 든 문장 (그림·표는 범주화로 자동 수정) |
| G5_BELOW_EMD | 읍면동보다 작은 단위의 표 |
| G6_FIGURE_FORMAT_SOURCE | png·jpg가 아닌 그림, 출처 표기가 없는 그림 |
| LLM_WHITELIST | (llm 단계) 화이트리스트 밖 필드 — 스키마 설계 11장 |
"""

from __future__ import annotations

from typing import Any

from oreum.rules import Rules
from oreum.schema.artifacts import (
    ArtifactBundle,
    FigureArtifact,
    GateCheck,
    GateReport,
    TableArtifact,
    TextArtifact,
)

RULE_ORDER = [
    "G1_RAW_ROWS",
    "G2_LEVEL_AS_TEXT",
    "G3_GROWTH_WITH_LEVEL",
    "G4_SMALL_CELLS",
    "G5_BELOW_EMD",
    "G6_FIGURE_FORMAT_SOURCE",
]
FIXES = {
    "G1_RAW_ROWS": "원본 행은 내보낼 수 없습니다. 집계한 결과만 남기세요.",
    "G2_LEVEL_AS_TEXT": "합계·평균 같은 값은 표나 문장으로 내보낼 수 없습니다. 그림으로만 반출됩니다.",
    "G3_GROWTH_WITH_LEVEL": (
        "증감률과 수준값을 함께 내보내면 원래 값이 복원됩니다. 묶음 A 또는 B 중 하나를 고르세요."
    ),
    "G4_SMALL_CELLS": "10 미만인 칸이 있습니다. «10 미만»으로 바꿔 다시 그립니다.",
    "G5_BELOW_EMD": "읍면동보다 작은 단위는 내보낼 수 없습니다.",
    "G6_FIGURE_FORMAT_SOURCE": (
        "그림은 png·jpg로, 출처(제주빅데이터센터, 데이터셋 이름·기간)를 표기해야 합니다."
    ),
    "LLM_WHITELIST": "AI에 보낼 수 없는 값이 있어 보내지 않았습니다.",
}
LEVEL_NUMBER_KINDS = {"level", "count"}  # 문장 속 단순집계

# LLM에 보내도 되는 필드 (스키마 설계 11장).
# 결과 객체는 스칼라 필드만, 계열(level·index·yoy)은 보내지 않습니다.
# target: 실제로 분석한 대상 한 줄 (지역·데이터 이름·기간. 계획에 적힌 것이고 데이터 값이 아님, 2026-11-16)
# focus: 현황 보고서의 초점 이름 (계획에 적힌 것, 2026-11-17)
LLM_TOP_KEYS = {"question", "target", "focus", "spec", "plan_check", "effect", "status", "anomaly"}
LLM_RESULT_KEYS = {
    "effect": {
        "route", "effect_pct", "sign", "z", "p", "n_placebo", "placebo_z_summary", "comparison", "excluded",
        "pretrend", "rain", "verdict", "downgrades", "undecidable_reasons", "route_changed_from_plan",
        "limitations", "seed",
    },
    # by_region: 지역이 여럿인 현황의 지역별 스칼라 (지역 이름·전년 대비·순위. 계열 없음, 2026-11-16)
    # facts: 현황에서 더 읽어 낸 스칼라 (가장 많은 달·적은 달, 주말이 많은지. 공개 데이터만 합계·평균·배수.
    # 센터 데이터의 수준 값은 만들 때부터 넣지 않음: oreum.analysis.facts.llm_facts, 2026-11-17)
    "status": {"total_growth_pct", "rank", "base", "by_region", "facts"},
    "anomaly": {"years", "island_z", "by_emd", "wording", "causal_blocked"},
}  # fmt: skip


def _is_level_figure(a: object) -> bool:
    return isinstance(a, FigureArtifact) and a.y_axis == "level"


def _check(rule: str, where: list[str], masked: int | None = None) -> GateCheck:
    return GateCheck(
        rule=rule, passed=not where, where=where, fix=FIXES[rule] if where else None, masked=masked
    )


def _checks(bundle: ArtifactBundle, rules: Rules) -> list[GateCheck]:
    arts = bundle.artifacts
    tables = [a for a in arts if isinstance(a, TableArtifact)]
    figures = [a for a in arts if isinstance(a, FigureArtifact)]
    texts = [a for a in arts if isinstance(a, TextArtifact)]
    min_cell = rules.gate.min_cell_count

    level_text = [t.id for t in texts if any(n.kind in LEVEL_NUMBER_KINDS for n in t.numbers)]
    level_tables = [t.id for t in tables if t.series_kind == "level"]
    growth_series = [t.id for t in tables if t.series_kind == "growth"]
    growth_series += [f.id for f in figures if f.y_axis == "growth"]
    levels = [f.id for f in figures if _is_level_figure(f)] + level_tables + level_text

    small = [
        a.id for a in [*tables, *(f for f in figures if _is_level_figure(f))]
        if a.min_cell_count is not None and a.min_cell_count < min_cell
    ]  # fmt: skip
    small += [t.id for t in texts if any(n.kind == "count" and abs(n.value) < min_cell for n in t.numbers)]
    bad_fig = [
        f.id for f in figures
        if f.format not in rules.gate.figure_formats or not (f.source_label or "").strip()
    ]  # fmt: skip
    return [
        _check("G1_RAW_ROWS", [t.id for t in tables if t.raw_rows]),
        _check("G2_LEVEL_AS_TEXT", level_tables + level_text),
        _check("G3_GROWTH_WITH_LEVEL", growth_series + levels if growth_series and levels else []),
        _check("G4_SMALL_CELLS", small, masked=0),
        _check("G5_BELOW_EMD", [t.id for t in tables if t.region_level == "below_emd"]),
        _check("G6_FIGURE_FORMAT_SOURCE", bad_fig),
    ]


def _label(passed: bool, checks: list[GateCheck]) -> str:
    if passed:
        return "사전 점검 통과"
    return "반출 불가: " + ", ".join(c.rule for c in checks if not c.passed)


def gate(bundle: ArtifactBundle, rules: Rules, stage: str = "save") -> GateReport:
    """묶음 점검 (자동 수정 없음). O등급만이면 모든 규칙 통과."""
    if bundle.grade == "O":
        checks = [GateCheck(rule=r, passed=True) for r in RULE_ORDER]
        return GateReport(stage=stage, passed=True, checks=checks, label="O등급: 반출 제한 없음")
    checks = _checks(bundle, rules)
    passed = all(c.passed for c in checks)
    return GateReport(stage=stage, passed=passed, checks=checks, label=_label(passed, checks))


def run_gate(bundle: ArtifactBundle, rules: Rules, stage: str = "save") -> tuple[GateReport, ArtifactBundle]:
    """점검 → G4만 자동 수정(그림·표의 10 미만 칸을 범주화하도록 표시) → 다시 점검.

    돌려주는 묶음은 수정이 반영된 것입니다. render_report는 min_cell_count가 기준값으로 올라간 그림·표를
    «10 미만» 범주로 다시 그려야 합니다. 문장 속 10 미만 건수는 자동으로 고치지 않습니다.
    """
    first = gate(bundle, rules, stage)
    g4 = next(c for c in first.checks if c.rule == "G4_SMALL_CELLS")
    if first.passed or g4.passed:
        return first, bundle
    min_cell, label = rules.gate.min_cell_count, rules.gate.small_cell_label
    fixed, fixes = [], []
    for a in bundle.artifacts:
        if a.id in g4.where and not isinstance(a, TextArtifact):
            fixed.append(a.model_copy(update={"min_cell_count": min_cell}))
            fixes.append(f"{a.id}: {min_cell} 미만 칸을 «{label}»으로 범주화")
        else:
            fixed.append(a)
    new = bundle.model_copy(update={"artifacts": fixed})
    second = gate(new, rules, stage)
    checks = [
        c.model_copy(update={"masked": len(fixes)}) if c.rule == "G4_SMALL_CELLS" else c
        for c in second.checks
    ]
    report = second.model_copy(update={"checks": checks, "auto_fixes": fixes})
    return report, new


# ---------------------------------------------------------------- llm 단계


def strip_for_llm(payload: dict[str, Any]) -> dict[str, Any]:
    """LLM에 보낼 값에서 화이트리스트 밖 필드를 떼어냅니다 (직렬화 단계)."""
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if key not in LLM_TOP_KEYS:
            continue
        if key in LLM_RESULT_KEYS and isinstance(value, dict):
            value = {k: v for k, v in value.items() if k in LLM_RESULT_KEYS[key]}
        out[key] = value
    return out


def gate_llm(payload: dict[str, Any]) -> GateReport:
    """LLM 호출 직전 점검. 떼어낸 뒤에도 화이트리스트 밖 필드가 남아 있으면 막습니다 (이중 확인)."""
    where = [k for k in payload if k not in LLM_TOP_KEYS]
    for key, allowed in LLM_RESULT_KEYS.items():
        value = payload.get(key)
        if isinstance(value, dict):
            where += [f"{key}.{k}" for k in value if k not in allowed]
    check = _check("LLM_WHITELIST", where)
    return GateReport(
        stage="llm", passed=check.passed, checks=[check],
        label="사전 점검 통과" if check.passed else "반출 불가: LLM_WHITELIST",
    )  # fmt: skip
