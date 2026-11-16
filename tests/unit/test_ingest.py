"""센터 CSV 반입 (profile_csv, center_panel) — 내장한 가상 포스 파일로 시험합니다."""

import shutil
from datetime import date

import pandas as pd
import pytest

from oreum.config import SYNTHETIC_DIR
from oreum.data.ingest import (
    IngestError,
    center_panel,
    file_header,
    is_synthetic,
    map_unknown,
    months_text,
    profile_csv,
    required_columns,
)
from oreum.pipeline import analyze, finish
from oreum.plan.check import plan_check
from oreum.plan.form import draft_from_form
from oreum.rules import default_rules
from oreum.schema.plan import DimFilter
from oreum.spec import get_spec

R = default_rules()
POS_DIR = SYNTHETIC_DIR / "center" / "1-19"
FORM = {
    "kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
    "targets": [{"emd_nm": "애월읍", "start": "2025-01-01", "end": "2025-06-30"}],
}  # fmt: skip


@pytest.fixture(scope="module")
def plan():
    d = draft_from_form(FORM, "애월읍 외식업 매출 2025년 상반기 추이")
    return d, plan_check(d, R, today=date(2026, 11, 4))


def _copy(tmp_path, skip=()):
    tmp_path.mkdir(parents=True, exist_ok=True)
    for f in POS_DIR.glob("*.csv"):
        if not any(s in f.name for s in skip):
            shutil.copy(f, tmp_path / f.name)
    return tmp_path


def test_가상_포스_18개월을_알아본다(plan):
    m = profile_csv(POS_DIR, *plan)
    assert (
        len(m.files) == 18 and m.missing == [] and m.unknown_files == []
    )  # 전년 대비용 12개월 + 상반기 6개월
    f = m.files[0]
    assert f.dataset_id == "center:1-19" and f.grade == "R" and f.encoding == "utf-8" and f.rows > 0
    assert f.period_covered == (date(2024, 1, 1), date(2024, 1, 31))
    assert is_synthetic(m)


def test_빠진_달을_짚는다(plan, tmp_path):
    m = profile_csv(_copy(tmp_path, skip=("202503",)), *plan)
    assert [(i.dataset_id, i.month) for i in m.missing] == [("center:1-19", "2025-03")]
    assert months_text(m.missing) == ["2025년 3월"]


def test_cp949와_BOM과_칼럼_순서를_가리지_않는다(plan, tmp_path):
    src = next(POS_DIR.glob("*202501*.csv"))
    df = pd.read_csv(src, dtype=str, encoding="utf-8")
    df[list(reversed(df.columns))].rename(columns=str.upper).to_csv(
        tmp_path / "a.csv", index=False, encoding="cp949"
    )
    df.to_csv(tmp_path / "b.csv", index=False, encoding="utf-8-sig")
    m = profile_csv(tmp_path, *plan)
    enc = {f.path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]: (f.encoding, f.issues) for f in m.files}
    assert enc["a.csv"] == ("cp949", ["ENCODING_GUESSED"])
    # 같은 달의 같은 행이라 하나만 씀 (전에는 두 파일을 모두 더해 두 배가 됐음, 2026-11-08)
    assert enc["b.csv"] == ("utf-8-sig", ["DUP_FILE"])


def test_모르는_파일은_따로_알린다(plan, tmp_path):
    (tmp_path / "memo.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    m = profile_csv(_copy(tmp_path), *plan)
    assert m.unknown_files == ["memo.csv"] and len(m.files) == 18


def test_모르는_파일을_칼럼_연결로_넣는다(plan, tmp_path):
    src = next(POS_DIR.glob("*202501*.csv"))
    df = pd.read_csv(src, dtype=str, encoding="utf-8")
    renamed = {c: f"항목_{i}" for i, c in enumerate(df.columns)}  # 헤더가 명세와 전혀 다른 파일
    df.rename(columns=renamed).to_csv(tmp_path / "x.csv", index=False, encoding="utf-8")
    m = profile_csv(tmp_path, *plan)
    assert m.unknown_files == ["x.csv"] and m.files == []
    assert file_header(tmp_path / "x.csv") == list(renamed.values())
    with pytest.raises(IngestError, match="필수 칼럼"):
        map_unknown(m, tmp_path, "x.csv", "center:1-19", {"sale_amt": "항목_11"}, *plan)
    cmap = {col: renamed[col] for col in required_columns(get_spec("center:1-19"))}
    m2 = map_unknown(m, tmp_path, "x.csv", "center:1-19", cmap, *plan)
    f = m2.files[0]
    assert m2.unknown_files == [] and f.match == "user_mapped" and f.column_map == cmap
    assert f.period_covered == (date(2025, 1, 1), date(2025, 1, 31)) and "2025-01" not in {
        i.month for i in m2.missing
    }
    panel, unmapped = center_panel(m2, "center:1-19", "pos_amt")
    assert unmapped == 0 and panel["value"].sum() == pd.to_numeric(df["sale_amt"]).sum()


def test_명세에_없는_칼럼이_있으면_갱신_경고(plan, tmp_path):
    src = next(POS_DIR.glob("*202501*.csv"))
    pd.read_csv(src, dtype=str, encoding="utf-8").assign(new_col="1").to_csv(
        tmp_path / "a.csv", index=False, encoding="utf-8"
    )
    m = profile_csv(tmp_path, *plan)
    assert m.files[0].dataset_id == "center:1-19" and m.files[0].issues == ["SCHEMA_CHANGED"]
    assert all(f.issues == [] for f in profile_csv(POS_DIR, *plan).files)


def test_업종으로_거르면_그_행만_센다(plan):
    m = profile_csv(POS_DIR, *plan)
    whole, _ = center_panel(m, "center:1-19", "pos_amt")
    raw = pd.concat(pd.read_csv(f, dtype=str, encoding="utf-8") for f in POS_DIR.glob("*.csv"))
    word = "한식"  # 가상 포스의 중분류 업종
    part, _ = center_panel(m, "center:1-19", "pos_amt", [DimFilter(column="biz_mid_nm", contains=word)])
    want = pd.to_numeric(raw.loc[raw["biz_mid_nm"].str.contains(word, regex=False), "sale_amt"]).sum()
    assert part["value"].sum() == want and 0 < want < whole["value"].sum()
    with pytest.raises(IngestError, match="«없는업종» 글자가 든 행이 없습니다"):
        center_panel(m, "center:1-19", "pos_amt", [DimFilter(column="biz_mid_nm", contains="없는업종")])


def test_거르기는_분석_한계에_적는다(plan):
    d, c = plan
    f = d.model_copy(update={"filters": [DimFilter(column="biz_mid_nm", contains="한식")]})
    a = analyze(f, c, R, manifest=profile_csv(POS_DIR, *plan))
    assert any("중분류업종명에 «한식» 글자가 든 행만" in n for n in a.notes) and a.status is not None


def test_반입_기록에는_행_내용이_없다(plan):
    text = profile_csv(POS_DIR, *plan).model_dump_json()
    assert "꼬치구이전문점" not in text and "Q01001" not in text  # 업종 이름·코드 (행 값)


def test_법정동을_행정동으로_합친_패널(plan):
    m = profile_csv(POS_DIR, *plan)
    panel, unmapped = center_panel(m, "center:1-19", "pos_amt")
    assert unmapped == 0 and (panel["period"] == "M").all() and (panel["grade"] == "R").all()
    assert panel["synthetic"].all() and panel["count"].notna().all()
    assert panel["emd_cd"].nunique() == 41  # 정방동·천지동은 법정동 데이터로 셀 수 없음
    raw = sum(pd.read_csv(f, encoding="utf-8")["sale_amt"].sum() for f in POS_DIR.glob("*.csv"))
    assert panel["value"].sum() == raw


def test_한_달_현황의_추이는_앞_자료까지_그린다(tmp_path):
    """월 단위 데이터를 한 달만 보면 지수 계열이 점 하나라, 추이 그림에 점만 찍혔음 (2026-11-16)."""
    form = {**FORM, "targets": [{"emd_nm": "애월읍", "start": "2025-06-01", "end": "2025-06-30"}]}
    d = draft_from_form(form, "q")
    c = plan_check(d, R, today=date(2026, 11, 4))
    a = analyze(d, c, R, manifest=profile_csv(POS_DIR, d, c))
    assert len(a.status.index_series) == 1  # 현황 수치(지수·순위·전년 대비)의 기준 기간은 그대로 한 달
    assert a.view == (date(2025, 6, 1), date(2025, 6, 30))
    assert len(a.wide_index) == 13 and a.wide_index[-1].date == date(2025, 6, 1)  # 전년 6월부터
    assert round(sum(p.index for p in a.wide_index) / 13, 1) == 100  # 그린 기간 평균 = 100
    ok, _ = finish(a, R, runs_dir=tmp_path, run_id="w", bundle_choice="A")
    assert ok and (tmp_path / "w" / "figures" / "fig_index.png").stat().st_size > 0


def test_긴_현황은_보는_기간만_그린다(plan):
    a = analyze(*plan, R, manifest=profile_csv(POS_DIR, *plan))
    assert a.wide_index is None and a.view is None and len(a.status.index_series) == 6


def test_전년_달이_없어_전년_대비를_못_내면_보고서에도_까닭을_적는다(tmp_path):
    """까닭이 화면에만 나오고 보고서에는 없어, 보고서만 보면 전년 대비가 말없이 빠져 있었음 (2026-11-16)."""
    from docx import Document

    from oreum.pipeline import no_yoy_reason

    form = {**FORM, "targets": [{"emd_nm": "애월읍", "start": "2025-06-01", "end": "2025-06-30"}]}
    d = draft_from_form(form, "q")
    c = plan_check(d, R, today=date(2026, 11, 4))
    folder = _copy(tmp_path / "csv", skip=("202406",))  # 전년 같은 달 파일을 받지 못함
    a = analyze(d, c, R, manifest=profile_csv(folder, d, c))
    assert a.status.total_growth_pct is None
    why = no_yoy_reason(a)
    assert "2024년 6월" in why or "2024-06" in why
    ok, _ = finish(a, R, runs_dir=tmp_path, run_id="n", bundle_choice="A")
    assert ok
    text = "\n".join(p.text for p in Document(tmp_path / "n" / "report.docx").paragraphs)
    assert no_yoy_reason(a, doc=True) in text and why not in text  # 보고서는 합니다체 (2026-11-16)


def test_시연_S02_애월_외식업_현황(plan, tmp_path):
    a = analyze(*plan, R, manifest=profile_csv(POS_DIR, *plan))
    assert a.grade == "R" and a.synthetic and a.status.rank is not None
    assert a.synthetic_csv  # 미리 보기가 아니라 가상 CSV를 읽은 것
    assert any("정방동" in n for n in a.notes)
    ok, _ = finish(a, R, runs_dir=tmp_path, run_id="a", bundle_choice="A")
    assert ok.gate.passed
    blocked, _ = finish(a, R, runs_dir=tmp_path, run_id="b", bundle_choice="A", add_level_figure=True)
    assert not blocked.gate.passed and "G3_GROWTH_WITH_LEVEL" in blocked.gate.label
    assert not (tmp_path / "b").exists()
    b, _ = finish(a, R, runs_dir=tmp_path, run_id="c", bundle_choice="B")
    assert b.gate.passed and any(p.name == "fig_level.png" for p in b.files)
