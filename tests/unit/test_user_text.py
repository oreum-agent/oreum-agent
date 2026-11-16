"""화면에 나가는 글에 영어 기술 용어가 섞이지 않게 (2026-11-10 실패 문구 점검).

사용자가 직접 써 보다가 «HTTP 403», Agent 기록의 영어 코드, «KeyError» 같은 오류 이름을 계속 찾았음.
정상 흐름만 시험해서 실패할 때의 말투는 아무도 보지 않았던 것. 새로 생겨도 여기서 걸리게 합니다.
"""

import re
from pathlib import Path

from oreum.config import ROOT
from oreum.report import messages as msg

# 화면 문구에 써도 되는 영어: 제품·회사 이름, 파일·폴더 이름, 단위, 키 입력 등
ALLOWED = {
    "A", "B", "C", "AI", "Agent", "Anthropic", "Claude", "OpenAI", "CSV", "PC", "PDF", "Word", "mm", "cp949",
    "env", "Ctrl+C", "Ctrl+V", "Downloads", "Users", "XXXX-XXXX-XXXX-XXXX", "gen_center_csv.py", "rules.yaml",
    "runs", "scripts",
}  # fmt: skip


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def test_화면_문구의_영어는_정해_둔_이름뿐이다():
    found = set()
    for name in dir(msg):
        if name.isupper():
            for s in _strings(getattr(msg, name)):
                found |= set(re.findall(r"[A-Za-z][A-Za-z0-9_.+-]*", re.sub(r"\{[^}]*\}", "", s)))
    new = sorted(found - ALLOWED)
    assert not new, f"새 영어 단어: {new} (한국어로 바꾸거나, 이름이면 ALLOWED에 추가)"


def _py(*dirs: str) -> list[Path]:
    return [p for d in dirs for p in (ROOT / d).rglob("*.py") if "__pycache__" not in p.parts]


def test_화면_코드는_오류_이름을_사용자에게_보이지_않는다():
    """«예상하지 못한 문제 (KeyError)»처럼 영어 오류 이름이 화면에 나갔음. 자세한 건 서버 창 로그로."""
    bad = [
        f"{p.relative_to(ROOT)}:{i}"
        for p in [*_py("app/views"), ROOT / "app" / "main.py"]
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if "__name__" in line and "__main__" not in line
    ]
    assert not bad, bad


def test_HTTP_숫자는_안에서만_쓰고_화면_문구에_넣지_않는다():
    """«HTTP 403»이 허브 보충 안내에 그대로 나갔음. 거절은 QuotaExceeded로 받아 쉬운 말로 바꿈."""
    bad = [
        f"{p.relative_to(ROOT)}:{i}"
        for p in _py("app", "oreum")
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"[\"'][^\"']*HTTP", line) and "QuotaExceeded(" not in line
    ]
    assert not bad, bad
