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


def test_실행기는_서버를_켜기_전에_첫_화면_모듈을_데워_둔다(tmp_path, capsys):
    """첫 실행에 빈 회색 박스만 1분 가까이 보였음 (2026-11-10). 미리 불러오고, 실패해도 멈추지 않음."""
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from launch import warm_up

    warm_up()
    assert "views.ask" in sys.modules and "views.result" in sys.modules
    saved = sys.modules.pop("views.ask")
    sys.modules["views.ask"] = None  # import가 실패하는 경우
    try:
        warm_up(tmp_path)
    finally:
        sys.modules["views.ask"] = saved
    assert "건너뜁니다" in capsys.readouterr().out


def test_서버_창은_이름으로_부르고_닫지_말라고_안내한다():
    """«검은 창»이라고만 써서 무슨 창인지 헷갈렸음 (2026-11-10). 창 제목과 안내 글이 같은 이름을 씀.
    제목은 실행기가 붙임 (bat에 한글을 두면 cmd가 줄을 잘못 읽음)."""
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from launch import INTRO, WINDOW_TITLE

    html = (ROOT / "packaging" / "loading.html").read_text(encoding="utf-8")
    assert WINDOW_TITLE == "오름 서버 - 닫지 마세요" and f"«{WINDOW_TITLE}» 창" in html
    assert any("닫지 마세요" in line for line in INTRO)


def test_start_bat에는_한글이_한_글자도_없다():
    """chcp 65001 뒤 cmd가 한글 줄의 위치를 잘못 읽어 «'치하는' is not recognized…»를 냈음 (2026-11-10,
    주석 «설치하는»의 가운데부터 명령으로 읽음). 한국어 안내는 실행기와 start_error.txt가 맡음."""
    raw = (ROOT / "packaging" / "start.bat").read_bytes()
    bad = [i for i, line in enumerate(raw.splitlines(), 1) if any(b > 0x7F for b in line)]
    assert not bad, f"한글 등 ASCII 밖 글자가 있는 줄: {bad}"
    err = (ROOT / "packaging" / "start_error.txt").read_text(encoding="utf-8")
    assert "python 폴더가 없습니다" in err and b"start_error.txt" in raw
    # pause는 «Press any key to continue»를 영어로 냄 → 숨기고 한국어 안내 파일을 보여 줌
    assert all(line.strip() != b"pause" for line in raw.splitlines()) and raw.count(b"pause >nul") == 2
    stopped = (ROOT / "packaging" / "start_stopped.txt").read_text(encoding="utf-8")
    assert "아무 키나" in err and "아무 키나" in stopped and b"start_stopped.txt" in raw


def test_첫_화면_가림막을_index_html에_한_번만_넣고_오름의_끝_표시로_걷는다(tmp_path):
    """화면 안 CSS는 부품이 그려진 뒤에야 걸려 반쯤 그린 화면이 보였음 (2026-11-10)."""
    import streamlit

    real = Path(streamlit.__file__).parent / "static" / "index.html"
    index = tmp_path / "streamlit" / "static" / "index.html"
    index.parent.mkdir(parents=True)
    index.write_text(real.read_text(encoding="utf-8"), encoding="utf-8")  # 지금 Streamlit의 진짜 index.html
    bp.add_first_load(tmp_path)
    bp.add_first_load(tmp_path)  # 두 번 불러도 한 번만
    html = index.read_text(encoding="utf-8")
    assert html.count('id="oreum-first-load"') == 1
    assert html.index('id="oreum-first-load"') < html.index("</head>")
    css = (ROOT / "packaging" / "first_load.css").read_text(encoding="utf-8")
    assert "body:not(:has(.or-ready))" in css and "90s" in css  # 표시가 끝내 안 나와도 걷힘

    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from views import ui

    assert 'class="or-ready"' in ui.READY  # 가림막이 기다리는 표시와 같은 이름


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
