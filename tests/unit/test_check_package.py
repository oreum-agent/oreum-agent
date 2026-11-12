"""만든 패키지 검사 (scripts/check_package.py) — 가짜 패키지 폴더로 걸리는 경우를 하나씩 봅니다.

실제 서버를 띄우는 부분(run_problems)은 패키지의 python이 있어야 해서 여기서는 보지 않습니다.
묶을 때마다 build_package.py 끝에서 실제로 돕니다.
"""

import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

from oreum.config import ROOT

SCRIPTS = ROOT / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cp = _load("check_package")
bp = _load("build_package")


@pytest.fixture(autouse=True)
def _bat을_실제로_돌리지_않는다(monkeypatch):
    """start.bat을 실제로 돌리면 이 PC의 브라우저에 탭이 열림. 시험에서는 부르는지만 봄."""
    monkeypatch.setattr(cp, "bat_problems", lambda root: [])


@pytest.fixture
def package(tmp_path) -> Path:
    """검사에 걸리지 않는 가장 작은 가짜 패키지 (python.exe 등은 빈 파일)."""
    root = tmp_path / "oreum-9.9"
    for name in cp.NEED:
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"")
    for name in ("start.bat", "loading.html", "start_error.txt", "start_stopped.txt"):
        shutil.copy2(ROOT / "packaging" / name, root / name)
    shutil.copy2(ROOT / "app" / "launch.py", root / "app" / "launch.py")
    (root / "lib" / "streamlit" / "static" / "index.html").write_bytes(
        b"<html><head><title>x</title>\n</head><body></body></html>\n"
    )
    bp.add_first_load(root / "lib")
    return root


def test_멀쩡한_패키지는_걸리지_않는다(package):
    assert cp.static_problems(package) == []


@pytest.mark.parametrize("name", [".env", "runs", "data/cache", "loading_port.js", "CLAUDE.md"])
def test_들어가면_안_되는_것이_있으면_걸린다(package, name):
    target = package / name
    if name in ("runs", "data/cache"):
        target.mkdir(parents=True)
    else:
        target.write_text("x", encoding="utf-8")
    assert any(name in p and "들어가면 안 되는" in p for p in cp.static_problems(package))


def test_있어야_할_파일이_없으면_걸린다(package):
    (package / "python" / "python.exe").unlink()
    assert any("python/python.exe" in p for p in cp.static_problems(package))


def test_화면_파일에_옛_안내가_남아_있으면_걸린다(package):
    """1.5에 옛 문구(«지난 결과»)가 남았는데 사람이 풀어 보고서야 알았음 (2026-11-10)."""
    index = package / "lib" / "streamlit" / "static" / "index.html"
    html = index.read_bytes().decode("utf-8")
    index.write_bytes(html.replace("오름 서버가 꺼졌습니다", "옛 문구").encode("utf-8"))
    problems = cp.static_problems(package)
    assert len(problems) == 1 and "oreum-server-closed" in problems[0] and "server_closed.js" in problems[0]


def test_화면_파일에_안내가_빠졌거나_두_번이면_걸린다(package):
    index = package / "lib" / "streamlit" / "static" / "index.html"
    html = index.read_bytes().decode("utf-8")
    block = html[html.index('<style id="oreum-first-load">') : html.index("</style>") + len("</style>")]
    index.write_bytes(html.replace(block, "").encode("utf-8"))
    assert any("oreum-first-load 덩어리가 0개" in p for p in cp.static_problems(package))
    index.write_bytes(html.replace(block, block + "\n" + block).encode("utf-8"))
    assert any("oreum-first-load 덩어리가 2개" in p for p in cp.static_problems(package))


def test_화면_파일이_하드링크로_이어져_있으면_걸린다(package, tmp_path):
    """uv가 캐시 파일을 하드링크로 붙여, 패키지에서 고치면 개발 환경까지 바뀌었음 (2026-11-10)."""
    index = package / "lib" / "streamlit" / "static" / "index.html"
    os.link(index, tmp_path / "uv_cache_copy.html")
    assert any("하드링크" in p for p in cp.static_problems(package))


def test_start_bat에_한글이_있거나_원본과_다르면_걸린다(package):
    bat = package / "start.bat"
    bat.write_bytes(bat.read_bytes() + "rem 설치하는 중\r\n".encode())
    problems = cp.static_problems(package)
    assert any("packaging/start.bat과 다릅니다" in p for p in problems)
    assert any("영어·숫자가 아닌 글자" in p for p in problems)


def test_실행기가_파일_감시를_끄지_않으면_걸린다(package):
    launch = package / "app" / "launch.py"
    text = launch.read_text(encoding="utf-8").replace(cp.WATCHER_OFF, '"--x", "y"')
    launch.write_text(text, encoding="utf-8")
    assert any("파일 감시" in p for p in cp.static_problems(package))


def test_파일_검사에서_걸리면_서버는_띄우지_않는다(package, monkeypatch):
    (package / ".env").write_text("x")
    monkeypatch.setattr(cp, "run_problems", lambda root: pytest.fail("서버를 띄우면 안 됨"))
    assert cp.check_package(package)


def test_상대_경로로_받아도_절대_경로로_바꿔_본다(package, monkeypatch):
    """묶는 스크립트가 상대 경로를 넘겨, 서버를 띄울 때 경로가 두 번 겹쳤음 (2026-11-11)."""
    seen = {}
    monkeypatch.setattr(cp, "run_problems", lambda root: (seen.setdefault("root", root), ([], 1.0))[1])
    monkeypatch.chdir(package.parent)
    assert cp.check_package(Path(package.name)) == []
    assert seen["root"].is_absolute() and seen["root"] == package.resolve()


def test_묶기는_검사에서_걸리면_zip을_지우고_멈춘다(tmp_path, monkeypatch):
    """걸린 패키지를 넘기지 못하게. 폴더는 살펴볼 수 있게 남깁니다."""
    monkeypatch.setattr(bp, "copy_python", lambda dst: (dst / "python.exe").parent.mkdir(parents=True))
    monkeypatch.setattr(bp, "install_lib", lambda python, dst: None)
    monkeypatch.setattr(bp, "add_first_load", lambda lib: None)
    monkeypatch.setattr(bp, "precompile", lambda python, dirs: None)
    monkeypatch.setattr(bp, "verify", lambda root: ["가짜 문제"])
    out = tmp_path / "dist"  # 걸리면 zip 경로를 찍기 전에 멈추므로 저장소 밖이어도 됨
    monkeypatch.setattr(sys, "argv", ["build_package.py", "--out", str(out)])
    with pytest.raises(SystemExit) as stop:
        bp.main()
    assert "가짜 문제" in str(stop.value) and "지웠습니다" in str(stop.value)
    assert not list(out.glob("*.zip")) and (out / "oreum-0.1").is_dir()


GUIDE = "[오름] python 폴더가 없습니다.\n[오름] 아무 키나 누르면 이 창이 닫힙니다.\n"


def test_python_폴더가_없을_때_안내가_그대로_나오고_1로_끝나면_걸리지_않는다():
    assert cp.missing_python_verdict(1, GUIDE.replace("\n", "\r\n").encode("utf-8"), b"", GUIDE) == []


@pytest.mark.parametrize(
    ("code", "stdout", "want"),
    [
        (0, GUIDE.encode("utf-8"), "종료 코드가 1이 아닙니다"),
        (1, GUIDE.encode("cp949"), "한국어 안내가 그대로 나오지 않습니다"),  # 글자가 깨져 나옴
        (1, b"", "한국어 안내가 그대로 나오지 않습니다"),
        (1, GUIDE.encode("utf-8") + "'치하는' is not recognized as an internal".encode(), "cmd 오류"),
        (1, GUIDE.encode("utf-8") + "'x'은(는) 내부 또는 외부 명령".encode(), "cmd 오류"),
    ],
)
def test_python_폴더가_없을_때_start_bat_결과가_어긋나면_걸린다(code, stdout, want):
    """start.bat에 한글 줄이 있어 cmd가 줄을 잘못 읽었음 (2026-11-10). 실제 실행 결과의 판정만 봄:
    실제로 돌리는 것은 Windows에서 패키지를 묶을 때 (bat_missing_python_problems)."""
    assert any(want in p for p in cp.missing_python_verdict(code, stdout, b"", GUIDE))


def test_start_bat은_서버가_뜬_패키지에서만_돌리고_끌_수_있다(package, monkeypatch):
    calls = []
    monkeypatch.setattr(cp, "bat_problems", lambda root: calls.append(root) or ["bat 문제"])
    monkeypatch.setattr(cp, "run_problems", lambda root: (["서버 문제"], None))
    assert cp.check_package(package) == ["서버 문제"] and not calls  # 서버가 안 뜨면 돌리지 않음
    monkeypatch.setattr(cp, "run_problems", lambda root: ([], 1.0))
    assert cp.check_package(package, bat=False) == [] and not calls
    assert cp.check_package(package) == ["bat 문제"] and calls == [package.resolve()]


def test_패키지_안_경로가_너무_길면_걸린다(package):
    """zip을 125자 폴더에 풀다 일부 파일이 안 풀렸음 (2026-11-12). 의존 패키지를 올려 경로가 모르는 새
    길어지면 조금만 깊은 폴더에서도 같은 일이 남. (시험에서 실제로 긴 폴더를 만들면 시험이 그 한도에
    걸리므로 기준을 낮춰 봄.)"""
    assert cp.static_problems(package) == []
    n, rel = cp.longest_inner_path(package)
    assert rel.startswith("oreum-9.9/") and n == len(rel) and (package.parent / rel).exists()
    assert n == max(len(f"oreum-9.9/{name}") for name in cp.NEED)
    problems = cp.path_problems(package, limit=n - 1)
    assert len(problems) == 1 and f"{n}자" in problems[0] and f"{259 - 1 - n}자를 넘으면" in problems[0]
    assert rel in problems[0]
