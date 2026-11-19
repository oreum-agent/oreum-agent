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
                 ".streamlit/config.toml", "data/hub/pop_daily.csv.gz", "data/hub/pop_cn_daily.csv.gz",
                 "data/hub/pop_fs_daily.csv.gz",
                 "data/hub/pop_fl_daily.csv.gz",
                 "data/ref/emd.csv",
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


def test_실행기는_쓰이는_포트를_건너뛴다(monkeypatch):
    """예전엔 8501을 다른 프로그램이 쓰면 오름이 뜨지 않았음 (요구사항 NFR-03).

    어느 포트가 막혔는지는 가짜로 정함. 전에는 진짜 포트 하나를 잡고 «그 옆 49개 중 하나는 비어 있다»고
    봤는데, Windows가 100개씩 막아 둔 구간(Hyper-V 등의 제외 범위) 바로 앞 포트가 잡히면 옆이 모두
    막혀 실패했음 (2026-11-11, 3만 번에 12번. 전체 시험에서 가끔 실패하던 원인).
    """
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    import launch

    blocked = {8501: OSError("쓰는 중"), 8502: PermissionError("Windows가 막아 둔 구간")}
    tried = []

    class FakeSocket:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def bind(self, addr):
            tried.append(addr)
            if addr[1] in blocked:
                raise blocked[addr[1]]

    monkeypatch.setattr(launch.socket, "socket", FakeSocket)
    assert launch.free_port(range(8501, 8511)) == 8503  # 쓰는 포트도, 막아 둔 포트도 건너뜀
    assert tried == [("127.0.0.1", 8501), ("127.0.0.1", 8502), ("127.0.0.1", 8503)]  # 이 PC에서만, 차례로
    assert launch.free_port(range(8501, 8503)) is None  # 모두 막혔으면 None


def test_실행기는_진짜로_쓰이는_포트를_쓰인다고_본다():
    """가짜가 아닌 진짜 소켓으로 한 번: 다른 프로그램이 잡은 포트는 비었다고 하지 않음.
    잡힌 그 포트 하나만 물으므로 이 PC의 다른 포트 상태와 무관."""
    import socket
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from launch import free_port

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert free_port([taken]) is None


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
    assert html.count('id="oreum-server-closed"') == 1  # 서버 꺼짐 안내도 한 번만
    assert html.index('id="oreum-server-closed"') < html.index("</head>")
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


def test_실행기는_고른_포트를_파일에_쓰고_옛_파일은_지운다(tmp_path):
    """loading.html이 포트 10개를 찔러 «모두 답할 때까지» 기다려 한 바퀴 3초였음 (2026-11-10)."""
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    import launch

    f = tmp_path / "loading_port.js"
    assert launch.write_port_file(8503, f)
    text = f.read_text(encoding="utf-8")
    assert "window.OREUM_LAUNCH" in text and "port: 8503" in text
    launch.clear_port_file(f)
    assert not f.exists()
    launch.clear_port_file(f)  # 없어도 오류 없음
    assert not launch.write_port_file(8503, tmp_path / "없는 폴더" / "loading_port.js")  # 못 쓰면 False


def test_실행기는_미리_불러오기_전에_포트_파일부터_쓴다(tmp_path, monkeypatch):
    """미리 불러오는 1.4초 동안에도 loading.html이 어느 포트를 기다릴지 알게."""
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    import launch
    from streamlit.web import cli

    f = tmp_path / "loading_port.js"
    f.write_text("window.OREUM_LAUNCH = {port: 8510, startedAt: 0};", encoding="utf-8")  # 지난번 것
    seen = {}
    monkeypatch.setattr(launch, "PORT_FILE", f)
    monkeypatch.setattr(launch, "set_title", lambda *a: True)
    monkeypatch.setattr(launch, "warm_up", lambda *a: seen.update(file=f.read_text(encoding="utf-8")))
    monkeypatch.setattr(launch, "free_port", lambda *a: 8504)
    monkeypatch.setattr(launch, "preload_ai", lambda *a: seen.update(ai=True))
    monkeypatch.setattr(cli, "main", lambda: 0)
    monkeypatch.setattr(sys, "argv", ["launch"])
    assert launch.main() == 0
    assert "port: 8504" in seen["file"]  # 미리 불러오기 때는 이미 이번 포트가 적혀 있음 (옛 8510 아님)
    assert seen["ai"]  # AI 라이브러리도 서버를 켜기 전에 뒤에서 불러오기 시작


def test_실행기는_AI_라이브러리를_뒤에서_미리_불러온다():
    """«키 저장»을 처음 누르면 그때 anthropic을 불러오느라 서버가 3초 묶여 화면이 굳어 보였음
    (2026-11-19 패키지 3.7 실측: 처음 2.97초, 두 번째 0.17초). 기다리지 않고 뒤에서, 실패해도 멈추지 않음."""
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    import launch

    from oreum.llm import KEY_OF

    assert set(launch.AI_LIBS) == set(KEY_OF)  # oreum/llm이 부르는 회사 모듈과 같은 목록
    t = launch.preload_ai()
    assert t.daemon  # 서버 창을 닫을 때 이 스레드가 붙잡지 않음
    t.join(60)
    assert not t.is_alive() and all(name in sys.modules for name in launch.AI_LIBS)
    assert launch._import_all(("oreum_no_such_module", "json")) == ["json"]  # 없는 모듈은 건너뛰고 계속


def test_start_bat은_불러오는_중_화면을_열기_전에_옛_포트_파일을_지운다():
    """그래야 loading.html이 읽는 파일은 늘 이번 실행의 것 (오름을 둘 켜 두면 옛 오름으로 넘어갔음)."""
    lines = (ROOT / "packaging" / "start.bat").read_text(encoding="ascii").splitlines()
    delete = next(i for i, x in enumerate(lines) if 'del /q "loading_port.js"' in x)
    open_page = next(i for i, x in enumerate(lines) if 'start "" "loading.html"' in x)
    launch_line = next(i for i, x in enumerate(lines) if "launch.py" in x and "python.exe" in x)
    assert delete < open_page < launch_line
    html = (ROOT / "packaging" / "loading.html").read_text(encoding="utf-8")
    assert "loading_port.js" in html and "OREUM_LAUNCH" in html and "PORT_FILE_WAIT" in html
    assert "Promise.all" not in html  # 모두 답할 때까지 기다리지 않음


def test_서버가_꺼지면_뜨는_영어_창의_문장을_한국어_안내가_모두_알고_있다():
    """서버 창을 닫으면 Streamlit이 «Connection error … streamlit run yourscript.py»를 영어로 띄웠음
    (2026-11-10). packaging/server_closed.js가 그 창의 글자를 바꾸는데, Streamlit을 올려 문장이 바뀌면
    말없이 영어로 돌아가므로
    지금 Streamlit 화면 파일에 그 문장이 그대로 있는지 봅니다."""
    import streamlit

    js = (ROOT / "packaging" / "server_closed.js").read_text(encoding="utf-8")
    bundle = "".join(
        f.read_text(encoding="utf-8", errors="ignore")
        for f in (Path(streamlit.__file__).parent / "static" / "static" / "js").glob("*.js")
    )
    for english in ("Connection error", "Is Streamlit still running?", "Streamlit server is not responding.",
                    "streamlit run yourscript.py"):  # fmt: skip
        assert english in bundle, f"Streamlit 문구가 바뀜: {english}"
        assert english in js, english
    assert "start.bat을 다시 실행해 주세요" in js and "오름 서버가 꺼졌습니다" in js


def test_패키지_실행기는_파일_감시를_끈다():
    """lib/의 파일 하나만 «바뀌어도» Streamlit이 자기 모듈까지 지워 화면이 멈췄음 (2026-11-10, 1.3 점검)."""
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from launch import streamlit_argv

    argv = streamlit_argv(8501)
    assert argv[argv.index("--server.fileWatcherType") + 1] == "none"
    assert argv[argv.index("--server.port") + 1] == "8501" and argv[:2] == ["streamlit", "run"]


def _index_with(tmp_path, body: bytes) -> Path:
    index = tmp_path / "streamlit" / "static" / "index.html"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_bytes(body)
    return index


def test_넣는_덩어리는_묶을_때마다_최신으로_바뀐다(tmp_path):
    """전에 넣은 덩어리가 있으면 «이미 들어 있음»으로 건너뛰어,
    1.5에 옛 문구(«지난 결과»)가 남았음 (2026-11-10)."""
    old = (b'<html><head><title>x</title>\n<style id="oreum-first-load">\nOLD-CSS</style>\n'
           b'<script id="oreum-server-closed">\nOLD-JS</script>\n</head><body></body></html>\n')  # fmt: skip
    index = _index_with(tmp_path, old)
    bp.add_first_load(tmp_path)
    html = index.read_bytes().decode("utf-8")
    assert "OLD-CSS" not in html and "OLD-JS" not in html
    assert html.count('id="oreum-first-load"') == 1 and html.count('id="oreum-server-closed"') == 1
    js = (ROOT / "packaging" / "server_closed.js").read_text(encoding="utf-8")
    assert js in html and b"\r\n" not in index.read_bytes()  # 줄 끝도 원본(LF) 그대로


def test_하드링크로_이어진_다른_파일은_바뀌지_않는다(tmp_path):
    """uv가 캐시 파일을 하드링크로 붙여,
    패키지 index.html을 고치면 uv 캐시와 개발 환경까지 바뀌었음 (2026-11-10)."""
    import os

    original = b"<html><head></head><body></body></html>\n"
    shared = tmp_path / "uv_cache_index.html"
    shared.write_bytes(original)
    index = tmp_path / "streamlit" / "static" / "index.html"
    index.parent.mkdir(parents=True)
    os.link(shared, index)
    bp.add_first_load(tmp_path)
    assert shared.read_bytes() == original and b"oreum-first-load" in index.read_bytes()


def test_lib는_복사본으로_설치한다(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(bp.subprocess, "run", lambda cmd, **kw: seen.setdefault("cmd", cmd))
    bp.install_lib(tmp_path / "python.exe", tmp_path / "lib")
    cmd = seen["cmd"]
    assert cmd[cmd.index("--link-mode") + 1] == "copy" and "--offline" in cmd
