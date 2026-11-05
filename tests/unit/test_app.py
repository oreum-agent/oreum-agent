from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from oreum.llm import make_client
from oreum.report import messages as msg

MAIN = Path(__file__).resolve().parents[2] / "app" / "main.py"


def test_첫_화면이_오류_없이_뜬다():
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert not at.exception
    assert any(msg.APP_TITLE in m.value for m in at.markdown)  # 머리글은 로고 칸과 함께 HTML로


def test_처음_안내는_알겠습니다를_누르면_숨는다():
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert any(msg.INTRO_TITLE in m.value for m in at.markdown)
    at.button(key="intro_ok").click().run(timeout=30)
    assert not at.exception and not any(msg.INTRO_TITLE in m.value for m in at.markdown)


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
def test_폼으로_계획을_세우고_가상_데이터로_판정까지():
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.exception and at.subheader[0].value == msg.REVIEW_TITLE
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=120)
    assert not at.exception
    shown = " ".join(m.value for m in at.markdown)
    assert any(text in shown for _, text in msg.VERDICT_BADGE.values())


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
def test_시연_S02_센터_폴더를_넣고_묶음_A에_수준_그림을_더하면_막힌다(tmp_path, monkeypatch):
    from datetime import date

    from oreum.config import SYNTHETIC_DIR

    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path)
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if o.startswith("외식업 포스 이용 현황(읍면동) · 총매출액"))
    at.selectbox[0].set_value(pos)
    next(r for r in at.radio if msg.FORM_HOW_OPTIONS["status"] in r.options).set_value("status")
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2026, 1, 1))
    at.date_input[1].set_value(date(2026, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(SYNTHETIC_DIR / "center" / "1-19")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert any("18개월 중 18개월 확인" in s.value for s in at.success)
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    assert not at.exception
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    assert any(msg.GATE_PASSED in s.value for s in at.success)
    at.checkbox[0].check().run(timeout=30)  # 선택을 바꾸면 잠겼던 보고서 버튼이 다시 열림
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    assert any("G3_GROWTH_WITH_LEVEL" in e.value for e in at.error)


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
def test_모르는_센터_파일을_화면에서_칼럼_연결한다(tmp_path):
    from datetime import date

    import pandas as pd

    from oreum.config import SYNTHETIC_DIR

    for f in (SYNTHETIC_DIR / "center" / "1-19").glob("*.csv"):
        df = pd.read_csv(f, dtype=str, encoding="utf-8")
        if "202601" in f.name:  # 한 달만 헤더를 바꿔 알아보지 못하게
            df = df.rename(columns={"sale_amt": "매출"})
        df.to_csv(tmp_path / f.name, index=False, encoding="utf-8")
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if o.startswith("외식업 포스 이용 현황(읍면동) · 총매출액"))
    at.selectbox[0].set_value(pos)
    next(r for r in at.radio if msg.FORM_HOW_OPTIONS["status"] in r.options).set_value("status")
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2026, 1, 1))
    at.date_input[1].set_value(date(2026, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(tmp_path)).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert any("18개월 중 17개월 확인" in s.value for s in at.warning)
    name = next(f.name for f in tmp_path.glob("*202601*.csv"))
    at.selectbox(key=f"map_{name}_sale_amt").set_value("매출")
    at.button(key=f"map_go_{name}").click().run(timeout=30)
    assert not at.exception
    assert any("18개월 중 18개월 확인" in s.value for s in at.success)


def test_재방문_코드로_계획을_불러온다():
    from datetime import date

    from oreum.report.revisit import RevisitPlan, encode, format_code

    plan = RevisitPlan(
        kind="single", dataset_id="hub:583", metric_id="pop_visit", targets=("50130250",),
        start=date(2024, 11, 28), length=4, rules_version=1, seed=20261120,
    )  # fmt: skip
    code = encode(plan)
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    at.sidebar.text_input[0].set_value(format_code(code)).run(timeout=30)
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert not at.exception and at.subheader[0].value == msg.REVIEW_TITLE
    assert any(r"대정읍 (2024-11-28\~2024-12-01)" in m.value for m in at.markdown)  # «~»는 취소선 방지


def test_재방문_코드_오타는_불러오기를_누르면_바로_알린다():
    """Enter 대신 «불러오기» 버튼 (2026-11-05). 빈 칸이어도 버튼은 잠그지 않고 안내."""
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    go = next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO)
    go.click().run(timeout=30)
    assert any(msg.REVISIT_EMPTY in e.value for e in at.sidebar.error)
    at.sidebar.text_input[0].set_value("2800-1NZZ-ZSRH-G800-0000-0816-MMG0-00EK").run(timeout=30)
    assert not at.sidebar.error  # 적기만 해서는 아무것도 하지 않음
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert any("맞지 않습니다" in e.value for e in at.sidebar.error)


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
def test_계획_확인에서_업종_거르기를_넣는다():
    from datetime import date

    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if o.startswith("외식업 포스 이용 현황(읍면동) · 총매출액"))
    at.selectbox[0].set_value(pos)
    next(r for r in at.radio if msg.FORM_HOW_OPTIONS["status"] in r.options).set_value("status")
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2026, 1, 1))
    at.date_input[1].set_value(date(2026, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    at.selectbox(key="filter_col").set_value("biz_mid_nm")
    at.text_input(key="filter_word").set_value("한식").run(timeout=30)
    next(b for b in at.button if b.label == msg.FILTER_ADD).click().run(timeout=30)
    assert not at.exception
    assert any("«한식» 글자가 든 행만" in m.value for m in at.markdown)
    assert at.session_state.draft.filters[0].contains == "한식" and at.session_state.check.ok


# ---------------------------------------------------------------- 전체 점검(2026-11-05)에서 고친 것


def _form(at, *, kind="single", regions=("대정읍",), start=None, end=None, metric=None):
    from datetime import date

    if metric:
        at.selectbox[0].set_value(next(o for o in at.selectbox[0].options if o.startswith(metric)))
    next(r for r in at.radio if msg.FORM_HOW_OPTIONS["status"] in r.options).set_value(kind)
    at.multiselect[0].set_value(list(regions))
    at.date_input[0].set_value(start or date(2024, 11, 28))
    at.date_input[1].set_value(end or date(2024, 12, 1))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    return at


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
@pytest.mark.parametrize(
    ("kw", "want"),
    [
        ({"regions": ()}, "지역을 한 곳 이상"),
        ({"start": date(2024, 12, 1), "end": date(2024, 11, 28)},
         "종료일(2024-11-28)이 시작일(2024-12-01)보다 빠릅니다"),
    ],
)  # fmt: skip
def test_폼_입력_오류는_한국어_한_줄로(kw, want):
    at = _form(AppTest.from_file(str(MAIN)).run(timeout=30), **kw)
    errors = " ".join(e.value for e in at.error)
    assert want in errors and "validation" not in errors and "pydantic" not in errors


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
def test_내장_데이터로_못_하는_계획은_계획_확인에서_막는다(monkeypatch):
    """예전엔 계획 확인을 통과하고 분석 실행에서야 «덮지 않습니다»로 막혔음."""
    from datetime import date

    monkeypatch.setattr("oreum.pipeline.fetch_hub", lambda *a, **k: type("C", (), {"days_missing": [1]})())
    at = _form(AppTest.from_file(str(MAIN)).run(timeout=30), start=date(2024, 6, 1), end=date(2024, 8, 31))
    assert any("이후인 경우만 판정할 수 있습니다" in e.value for e in at.error)
    assert next(b for b in at.button if b.label == msg.REVIEW_GO).disabled
    assert not any("하루 한도" in w.value for w in at.warning)  # 보충을 껐으면 한도 안내는 없음


@pytest.mark.skipif(make_client() is not None, reason="AI 키가 있으면 폼 대신 계획 루프가 뜸")
def test_빈_폴더는_한_줄로_알리고_센터_결과에_유동인구_한계가_없다(tmp_path, monkeypatch):
    from datetime import date

    from oreum.config import SYNTHETIC_DIR

    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path / "runs")
    at = _form(
        AppTest.from_file(str(MAIN)).run(timeout=30), kind="status", regions=("애월읍",),
        start=date(2026, 1, 1), end=date(2026, 6, 30), metric="외식업 포스 이용 현황(읍면동) · 총매출액",
    )  # fmt: skip
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    (tmp_path / "empty").mkdir()
    at.text_input(key="center_dir").set_value(str(tmp_path / "empty")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert [e.value for e in at.error] == [msg.GET_FOLDER_NO_CSV]
    assert not any(b.label == msg.GET_RUN_PARTIAL for b in at.button)
    at.text_input(key="center_dir").set_value(str(SYNTHETIC_DIR / "center" / "1-19")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    captions = " ".join(c.value for c in at.caption)
    assert msg.LIMIT_POP_ESTIMATE not in captions and msg.LIMIT_SPILLOVER not in captions
    assert any(m.label.startswith("41곳 중 순위") for m in at.metric)  # 법정동 데이터는 41곳


def test_설정에_허브_키_칸이_있다():
    """센터가 자기 허브 키를 넣는 곳 (데이콘 답변: 참가자 키를 쓰지 말고 설정 방법 제공)."""
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert any(msg.SETTING_HUB_KEY in c.value for c in at.sidebar.caption)
    assert any(t.key == "key_hub" for t in at.sidebar.text_input)
