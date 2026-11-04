from pathlib import Path

from streamlit.testing.v1 import AppTest

from oreum.report import messages as msg

MAIN = Path(__file__).resolve().parents[2] / "app" / "main.py"


def test_첫_화면이_오류_없이_뜬다():
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert not at.exception
    assert msg.APP_TITLE in at.title[0].value
