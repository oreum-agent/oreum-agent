"""스키마 설계 문서의 예시 JSON이 모델을 통과하는지, 잘못된 값은 막는지 확인합니다."""

import pytest
from pydantic import ValidationError

from oreum.schema import AnalysisPlan, ArtifactBundle, EffectResult, GateReport, SpecDataset, StatusResult
from oreum.schema.plan import PlanDraft

PLAN = {
    "plan_id": "p_8f3a",
    "question": "2024년 방어축제 때 대정읍에 사람이 늘었나?",
    "kind": "single",
    "metric_id": "pop_visit",
    "dataset_ids": ["hub:583"],
    "targets": [{"emd_cd": "50130259", "emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
    "period": "D",
    "fetch_range": {"start": "2023-11-01", "end": "2024-12-31"},
    "direction": "two",
    "purpose": "report",
    "commercial": False,
    "rain": {"use": True, "source": "kma_asos"},
    "expected": {"route": "spatial", "cap": "strong", "reasons": []},
    "revisions": [{"n": 1, "problem": "읍면동별 조회만 가능, 559개 파일", "change": "center:4-11 → hub:583"}],
    "locked": True,
    "rules_version": 1,
}


def target(start: str, end: str, cd: str = "50130259", nm: str = "대정읍") -> dict:
    return {"emd_cd": cd, "emd_nm": nm, "start": start, "end": end}


def test_설계_문서의_계획_예시가_통과한다():
    plan = AnalysisPlan.model_validate(PLAN)
    assert plan.targets[0].emd_nm == "대정읍"


def test_single에_대상이_2곳이면_거부():
    bad = {**PLAN, "targets": [target("2024-11-28", "2024-12-01"), target("2024-11-28", "2024-12-01")]}
    with pytest.raises(ValidationError, match="single"):
        AnalysisPlan.model_validate(bad)


def test_multi는_시작일이_같아야_한다():
    ok = {
        **PLAN,
        "kind": "multi",
        "targets": [target("2024-05-01", "2024-05-31"), target("2024-05-01", "2024-05-31")],
    }
    AnalysisPlan.model_validate(ok)
    bad = {**ok, "targets": [target("2024-05-01", "2024-05-31"), target("2024-06-01", "2024-06-30")]}
    with pytest.raises(ValidationError, match="multi"):
        AnalysisPlan.model_validate(bad)


def test_staggered는_시작일이_달라야_한다():
    bad = {**PLAN, "kind": "staggered", "targets": [target("2024-03-01", "2024-03-31")] * 2}
    with pytest.raises(ValidationError, match="staggered"):
        AnalysisPlan.model_validate(bad)


def test_대상은_최대_4곳():
    many = [target("2024-05-01", "2024-05-31")] * 5
    with pytest.raises(ValidationError):
        AnalysisPlan.model_validate({**PLAN, "kind": "multi", "targets": many})


def test_종료일이_시작일보다_빠르면_거부():
    with pytest.raises(ValidationError, match="종료일"):
        AnalysisPlan.model_validate({**PLAN, "targets": [target("2024-12-01", "2024-11-28")]})


def test_행정동_코드는_8자리():
    with pytest.raises(ValidationError):
        AnalysisPlan.model_validate({**PLAN, "targets": [target("2024-11-28", "2024-12-01", cd="5013")]})


def test_계획_초안에는_잠금_필드가_없다():
    draft = {
        k: v
        for k, v in PLAN.items()
        if k not in {"plan_id", "expected", "revisions", "locked", "rules_version"}
    }
    PlanDraft.model_validate(draft)
    with pytest.raises(ValidationError):
        PlanDraft.model_validate({**draft, "locked": True})


SPEC = {
    "id": "center:1-08",
    "name_ko": "카드 이용 현황(읍면동)_v02",
    "source": "center",
    "grade": "R",
    "provider": "비씨카드",
    "period": "M",
    "available_from": "2025-05",
    "region_level": "bjd",
    "whole_region_one_file": None,
    "keywords": ["카드", "소비", "매출", "업종"],
    "columns": [
        {"en": "base_year_month", "ko": "년월", "type": "STRING", "role": "date", "format": "YYYYMM"},
        {"en": "bjd", "ko": "법정동", "type": "STRING", "role": "region"},
        {"en": "biz_cd", "ko": "업종코드", "type": "STRING", "role": "dim"},
        {"en": "use_cnt", "ko": "이용건수", "type": "INT", "role": "count"},
        {"en": "use_amt", "ko": "이용금액", "type": "BIGINT", "role": "amount", "count_pair": "use_cnt"},
    ],
    "metrics": ["card_amt", "card_cnt"],
    "fingerprint": ["base_year_month", "bjd", "biz_cd", "use_cnt", "use_amt"],
}


def test_명세_예시가_통과한다():
    SpecDataset.model_validate(SPEC)


def test_금액_칼럼에_건수_짝이_없으면_거부():
    cols = [*SPEC["columns"][:-1], {"en": "use_amt", "ko": "이용금액", "type": "BIGINT", "role": "amount"}]
    with pytest.raises(ValidationError, match="count_pair"):
        SpecDataset.model_validate({**SPEC, "columns": cols})


def test_fingerprint_칼럼이_columns에_없으면_거부():
    with pytest.raises(ValidationError, match="fingerprint"):
        SpecDataset.model_validate({**SPEC, "fingerprint": ["nope"]})


EFFECT = {
    "route": "spatial",
    "effect_pct": 11.0,
    "sign": "+",
    "z": 3.1,
    "p": 0.026,
    "n_placebo": 38,
    "placebo_z_summary": {"max_abs": 2.6, "rank": 1},
    "comparison": [{"emd_cd": "50130310", "emd_nm": "남원읍", "corr": 0.93}],
    "excluded": {"neighbors": ["안덕면", "한경면"], "small_sample": ["추자면", "우도면"]},
    "pretrend": {"p": 0.41, "pass": True},
    "rain": {"status": "done", "effect_pct_no_rain": 10.2, "rain_days_removed": 1},
    "verdict": "strong",
    "downgrades": [],
    "route_changed_from_plan": False,
    "limitations": ["LIM_POP_ESTIMATE", "LIM_CONCURRENT_EVENTS", "LIM_SPILLOVER"],
    "seed": 20261120,
}


def test_효과_결과_예시가_통과하고_pass_키로_다시_나간다():
    result = EffectResult.model_validate(EFFECT)
    assert result.pretrend is not None and result.pretrend.passed
    assert result.model_dump(mode="json")["pretrend"] == {"p": 0.41, "pass": True}


def test_판단_불가에는_사유가_필요하다():
    with pytest.raises(ValidationError, match="사유"):
        EffectResult.model_validate({**EFFECT, "verdict": "undecidable"})
    EffectResult.model_validate({**EFFECT, "verdict": "undecidable", "undecidable_reasons": ["FEW_PLACEBO"]})


def test_현황_예시가_통과한다():
    StatusResult.model_validate(
        {
            "index_series": [{"date": "2025-01-01", "index": 92.0}],
            "level_series": [{"date": "2025-01-01", "value": 412000000, "count": 5210}],
            "yoy": [{"date": "2025-01-01", "pct": 3.1}],
            "total_growth_pct": 2.0,
            "rank": {"value": 9, "of": 43},
            "base": "2024 월평균 = 100",
        }
    )


def test_출력_묶음은_종류별로_구분된다():
    bundle = ArtifactBundle.model_validate(
        {
            "grade": "R",
            "bundle": "A",
            "artifacts": [
                {"id": "fig_trend", "kind": "figure", "path": "추이_지수.png", "y_axis": "index"},
                {
                    "id": "tbl_yoy",
                    "kind": "table",
                    "path": "증감률표.png",
                    "columns": ["month", "yoy_pct"],
                    "series_kind": "growth",
                },
                {"id": "txt_answer", "kind": "text", "numbers": [{"value": 2.0, "kind": "growth"}]},
            ],
        }
    )
    assert [a.kind for a in bundle.artifacts] == ["figure", "table", "text"]


def test_반출_점검_예시가_통과한다():
    GateReport.model_validate(
        {
            "stage": "save",
            "passed": False,
            "checks": [
                {"rule": "G1_RAW_ROWS", "passed": True},
                {
                    "rule": "G3_GROWTH_WITH_LEVEL",
                    "passed": False,
                    "where": ["fig_level", "tbl_yoy"],
                    "fix": "묶음을 하나만 고르세요",
                },
                {"rule": "G4_SMALL_CELLS", "passed": True, "masked": 0},
            ],
            "label": "사전 점검 통과",
        }
    )
