from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from oreum.llm import make_client
from oreum.report import messages as msg

MAIN = Path(__file__).resolve().parents[2] / "app" / "main.py"


def test_첫_화면이_오류_없이_뜬다():
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert not at.exception
    assert msg.APP_TITLE in at.title[0].value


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
