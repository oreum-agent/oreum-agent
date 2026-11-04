"""반출 사전 점검 gate — 골든셋 G-01~G-16과 규칙별 세부."""

import pytest

from oreum.gate import RULE_ORDER, gate, gate_llm, run_gate, strip_for_llm
from oreum.rules import default_rules
from oreum.schema.artifacts import GateReport
from tests.golden.gate_cases import BUNDLE_A, CASES, LLM_BLOCKED, LLM_OK, fig, r_bundle, tbl, txt

R = default_rules()


def _failed(report: GateReport) -> list[str]:
    return [c.rule for c in report.checks if not c.passed]


@pytest.mark.golden_fast
@pytest.mark.parametrize("case_id", sorted(CASES))
def test_골든_반출_점검(case_id):
    bundle, stage, expect, rules_hit = CASES[case_id]
    report = gate(bundle, R, stage)
    GateReport.model_validate(report.model_dump())
    if expect == "pass":
        assert report.passed, _failed(report)
        return
    assert not report.passed
    assert set(rules_hit) <= set(_failed(report))
    fixed_report, fixed = run_gate(bundle, R, stage)
    if expect == "fix":
        assert fixed_report.passed and fixed_report.auto_fixes
        g4 = next(c for c in fixed_report.checks if c.rule == "G4_SMALL_CELLS")
        assert g4.masked == 1
        assert all((a.min_cell_count or 10) >= 10 for a in fixed.artifacts)
    else:
        assert not fixed_report.passed


@pytest.mark.golden_fast
def test_골든_G12_LLM_화이트리스트():
    blocked = gate_llm(LLM_BLOCKED)
    assert not blocked.passed and blocked.checks[0].where == ["status.baseline_level_mean"]
    assert gate_llm(LLM_OK).passed
    assert gate_llm(strip_for_llm(LLM_BLOCKED)).passed


def test_보고서는_규칙_6개를_모두_적는다():
    report = gate(r_bundle(*BUNDLE_A), R)
    assert [c.rule for c in report.checks] == RULE_ORDER
    assert report.label == "사전 점검 통과"


def test_O등급만이면_제한_없음():
    report = gate(r_bundle(tbl("raw", None, raw_rows=True), grade="O", bundle=None), R)
    assert report.passed and report.label == "O등급: 반출 제한 없음"


def test_막히면_이유와_고칠_방법을_알려준다():
    bundle, *_ = CASES["G-06"]
    report = gate(bundle, R)
    g3 = next(c for c in report.checks if c.rule == "G3_GROWTH_WITH_LEVEL")
    assert set(g3.where) == {"tbl_yoy", "fig_level"} and "묶음 A 또는 B" in g3.fix
    assert report.label == "반출 불가: G3_GROWTH_WITH_LEVEL"


def test_섞인_묶음은_R_규칙을_적용한다():
    # 출처가 O+R로 섞이면 묶음 등급은 R (골든셋 G-03 변형)
    bundle = r_bundle(tbl("tbl_yoy", "growth"), tbl("tbl_level", "level"), grade="R")
    assert "G3_GROWTH_WITH_LEVEL" in _failed(gate(bundle, R))


def test_문장_속_10_미만_건수는_자동으로_고치지_않는다():
    bundle = r_bundle(*BUNDLE_A, txt("txt_small", (3, "count")))
    report, _ = run_gate(bundle, R)
    assert not report.passed and "G4_SMALL_CELLS" in _failed(report)


def test_지수_그림의_작은_칸은_범주화_대상이_아니다():
    # 지수 그림은 수준을 드러내지 않으므로 G4 대상이 아님 (수준 그림·표만)
    assert gate(r_bundle(fig("fig_index", "index", min_cell_count=3)), R).passed


def test_증감률_스칼라_하나는_수준_그림과_함께_나가도_된다():
    # 묶음 B: 기간 전체 증감률 스칼라는 허용, 증감률 계열(표·그림)은 금지
    ok = r_bundle(fig("fig_level", "level", min_cell_count=20), txt("t", (4.2, "growth")), bundle="B")
    assert gate(ok, R).passed
    bad = r_bundle(fig("fig_level", "level", min_cell_count=20), fig("fig_growth", "growth"), bundle="B")
    assert "G3_GROWTH_WITH_LEVEL" in _failed(gate(bad, R))
