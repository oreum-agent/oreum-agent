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
                 ".streamlit/config.toml", "data/hub/pop_daily.csv.gz", "data/ref/emd.csv",
                 "출처와_라이선스.md"):  # fmt: skip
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


def _notice() -> str:
    return (ROOT / "출처와_라이선스.md").read_text(encoding="utf-8")


def test_출처_문서의_패키지_표가_lock과_같다():
    """NFR-18: 제출 zip에 묶이는 패키지가 모두 버전·라이선스와 함께 적혀 있어야 합니다.
    어긋나면 uv run python scripts/build_notice.py로 다시 만듭니다."""
    import re

    lock = dict(
        (m.group(1).lower(), m.group(2))
        for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines()
        if (m := re.match(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", line))
    )
    block = _notice().split("<!-- packages:start -->")[1].split("<!-- packages:end -->")[0]
    rows = {}
    for line in block.splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) == 3 and cells[0] not in ("패키지", "---"):
            rows[cells[0]] = (cells[1], cells[2])
    assert {k: v[0] for k, v in rows.items()} == lock
    assert all(lic for _, lic in rows.values())


def test_출처_문서에_고를_수_있는_AI_모델이_모두_있다():
    from oreum.llm import model_options

    text = _notice()
    for mid, m in model_options().items():
        assert f"`{mid}`" in text and m["name"] in text, mid


def test_패키지_번호는_0_1씩_오르고_0_9_다음은_1_0():
    assert bp.next_number([]) == (0, 1)
    assert bp.label(bp.next_number([(0, 1)])) == "0.2"
    assert bp.label(bp.next_number([(0, 8), (0, 9)])) == "1.0"
    assert bp.label(bp.next_number([(1, 0)])) == "1.1"


def test_패키지는_최근_3개만_남기고_오래된_zip과_폴더를_지운다(tmp_path):
    for n in ("0.1", "0.2", "0.3", "0.4", "0.10"):  # 0.10은 규칙 밖 이름이라 건드리지 않음
        (tmp_path / f"oreum-{n}.zip").write_bytes(b"")
    (tmp_path / "oreum-0.1").mkdir()
    (tmp_path / "oreum-0.4").mkdir()
    assert bp.packages(tmp_path) == [(0, 1), (0, 2), (0, 3), (0, 4)]
    assert bp.prune(tmp_path) == ["oreum-0.1"]
    assert bp.packages(tmp_path) == [(0, 2), (0, 3), (0, 4)]
    assert not (tmp_path / "oreum-0.1").exists() and (tmp_path / "oreum-0.4").exists()
    assert (tmp_path / "oreum-0.10.zip").exists()
    assert bp.prune(tmp_path) == []  # 3개 이하면 그대로


def test_0_9_다음_1_0이_가장_최근으로_정렬된다(tmp_path):
    for n in ("0.8", "0.9", "1.0", "1.1"):
        (tmp_path / f"oreum-{n}.zip").write_bytes(b"")
    assert bp.prune(tmp_path) == ["oreum-0.8"]
    assert bp.label(bp.next_number(bp.packages(tmp_path))) == "1.2"
