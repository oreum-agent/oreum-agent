"""로고: 제주데이터허브의 고래 심볼 (2026-11-17 사용자 결정. 전에는 초록 칸의 산 모양과 산 이모지).

로고는 네 곳에 있습니다: 사이드바 맨 위와 소개 화면(ui.brand), 불러오는 화면(packaging/loading.html),
브라우저 탭 아이콘(app/main.py의 page_icon). 한 곳만 바꾸고 다른 곳을 잊지 않게 함께 봅니다.
"""

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
STATIC = ROOT / "app" / "static"
PNG = b"\x89PNG\r\n\x1a\n"
MOUNTAIN = "M2 19 L9 8"  # 예전 산 모양 SVG의 앞머리


def test_로고와_탭_아이콘_그림_파일이_있다():
    for name in ("oreum-logo.png", "oreum-favicon.png"):
        assert (STATIC / name).read_bytes().startswith(PNG), name


def test_사이드바와_소개_화면의_로고는_고래_그림이다():
    from views import ui

    html = ui.brand()
    data = base64.b64encode((STATIC / "oreum-logo.png").read_bytes()).decode("ascii")
    assert f'<img src="data:image/png;base64,{data}"' in html
    assert MOUNTAIN not in html and "<svg" not in html


def test_불러오는_화면의_로고도_같은_그림이다():
    html = (ROOT / "packaging" / "loading.html").read_text(encoding="utf-8")
    data = base64.b64encode((STATIC / "oreum-logo.png").read_bytes()).decode("ascii")
    assert f"data:image/png;base64,{data}" in html  # 서버가 뜨기 전이라 파일 주소가 아니라 글자로 넣음
    assert MOUNTAIN not in html


def test_탭_아이콘은_산_이모지가_아니라_그림_파일이다():
    src = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert "oreum-favicon.png" in src and "page_icon=str(ICON)" in src
    assert "⛰" not in src
