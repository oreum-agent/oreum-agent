"""제출 패키지 구성 (scripts/build_package.py) — 실제로 만들지는 않고 파일 목록·검사만."""

import importlib.util
from pathlib import Path

from oreum.config import ROOT

spec = importlib.util.spec_from_file_location("build_package", ROOT / "scripts" / "build_package.py")
bp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bp)


def test_앱_부분에_필요한_파일이_있고_금지_파일은_없다():
    files = {f.as_posix() for f in bp.app_files()}
    for need in ("app/main.py", "oreum/pipeline.py", "rules.yaml", "spec_dict.json", "requirements.lock",
                 ".streamlit/config.toml", "data/hub/pop_daily.csv.gz", "data/ref/emd.csv"):  # fmt: skip
        assert need in files, need
    assert not [f for f in files if bp.FORBIDDEN.search(f)]
    assert not [f for f in files if "__pycache__" in f]
    assert bp.check(bp.app_files()) == []


def test_키_모양_문자열을_잡는다(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text('KEY = "sk-ant-abcdefghijklmnop"\n', encoding="utf-8")
    (tmp_path / "b.txt").write_text("ANTHROPIC_API_KEY=abcdefgh1234\n", encoding="utf-8")
    (tmp_path / "c.py").write_text('name = "ANTHROPIC_API_KEY"\n', encoding="utf-8")
    monkeypatch.setattr(bp, "ROOT", tmp_path)
    problems = bp.check([Path("a.py"), Path("b.txt"), Path("c.py")])
    assert len(problems) == 2 and all("키로 보이는" in p for p in problems)


def test_start_bat은_CRLF이고_패키지_안의_python으로_실행한다():
    raw = (ROOT / "packaging" / "start.bat").read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode("utf-8")
    assert r'"python\python.exe" app\launch.py' in text  # 빈 포트를 골라 streamlit을 띄움 (2026-11-06)
    assert "PYTHONPATH=%~dp0lib;%~dp0" in text and "chcp 65001" in text


def test_lock은_uv_lock과_같은_버전이다():
    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    for pkg in ("streamlit==", "pandas==", "anthropic==", "matplotlib==", "python-docx=="):
        assert pkg in lock
    assert "pytest" not in lock and "ruff" not in lock  # 개발 도구는 빼고


def test_실행기는_쓰이는_포트를_건너뛴다():
    """예전엔 8501을 다른 프로그램이 쓰면 오름이 뜨지 않았음 (요구사항 NFR-03)."""
    import socket
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from launch import free_port

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert free_port(range(taken, taken + 1)) is None
        got = free_port(range(taken, taken + 50))
        assert got is not None and got != taken


def test_불러오는_중_화면과_실행기는_같은_포트와_오름_그림을_본다():
    import re
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from launch import PORTS

    html = (ROOT / "packaging" / "loading.html").read_text(encoding="utf-8")
    ports = [int(x) for x in re.search(r"const PORTS = \[([\d, ]+)\]", html).group(1).split(",")]
    assert ports == list(PORTS)
    assert "/app/static/oreum-ping.png" in html and (ROOT / "app" / "static" / "oreum-ping.png").exists()
