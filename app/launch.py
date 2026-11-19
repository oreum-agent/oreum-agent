"""start.bat이 부르는 실행기: 비어 있는 포트를 골라 오름(Streamlit)을 띄웁니다.

예전엔 8501 포트를 고정으로 써서, 다른 프로그램(또는 이미 켜 둔 오름)이 그 포트를 쓰면 오름이 뜨지 않았습니다.
8501부터 8510까지 차례로 보고 처음 비어 있는 포트를 씁니다. 고른 포트는 loading_port.js에 적어 불러오는 중
화면(loading.html)이 그 포트만 기다리게 합니다. 그 파일이 없을 때만 loading.html이 같은 범위를 찾으며,
어느 쪽이든 오름만 가진 그림(app/static/oreum-ping.png)이 받아지는 포트로 넘어갑니다.
"""

from __future__ import annotations

import contextlib
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTS = range(8501, 8511)  # loading.html의 PORTS와 같아야 함
# 실행기가 고른 포트를 loading.html에 알리는 파일 (loading.html과 같은 폴더). 예전엔 loading.html이 포트
# 10개를 한꺼번에 찔러 «모두 답할 때까지» 기다렸는데, Windows는 닫힌 포트마다 실패까지 2초가 걸려 한 바퀴가
# 3초였고, 오름을 둘 켜 두면 먼저 켠(옛) 오름으로 넘어갔음 (2026-11-10 실측). 옛 파일은 start.bat이 지움.
PORT_FILE = ROOT / "loading_port.js"


def write_port_file(port: int, path: Path | None = None) -> bool:
    """loading.html이 읽을 «이번에 연 포트». 쓰지 못하면 False (그러면 loading.html이 10개를 찾음).

    켠 시각(startedAt)은 기록으로만 둠: 옛 파일은 start.bat이 loading.html을 열기 전에 지우므로 시각으로
    거르지 않음 (시각으로 거르면 브라우저가 늦게 뜰 때 새 파일까지 버려짐).
    """
    started = int(time.time() * 1000)
    try:
        (path or PORT_FILE).write_text(
            f"window.OREUM_LAUNCH = {{port: {port}, startedAt: {started}}};\n", encoding="utf-8"
        )
    except OSError:
        return False
    return True


def clear_port_file(path: Path | None = None) -> None:
    """지난번 실행이 남긴 파일을 지움 (start.bat도 지우지만, launch.py만 따로 실행할 때를 위해)."""
    with contextlib.suppress(OSError):
        (path or PORT_FILE).unlink(missing_ok=True)


def free_port(ports=PORTS, host: str = "127.0.0.1") -> int | None:
    """처음 비어 있는 포트. 모두 쓰이고 있으면 None."""
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
            return port
    return None


def warm_up(app_dir: Path = ROOT / "app") -> None:
    """서버를 켜기 전에 무거운 모듈을 불러오고 Streamlit 화면 파일을 한 번 읽어 둡니다.

    압축을 막 푼 첫 실행은 디스크·백신 검사가 차가워서, 예전엔 서버가 먼저 뜬 뒤 브라우저가
    빈 회색 박스만 띄운 채 1분 가까이 멈춘 것처럼 보였습니다 (2026-11-10 실측). 여기서 미리 데워 두면
    그동안 loading.html의 «불러오고 있습니다» 화면이 계속 보이고, 서버가 뜬 뒤에는 오름 화면이
    한 번에 나옵니다.
    데우다 실패해도 오름은 그대로 켭니다 (첫 화면이 조금 느릴 뿐).
    """
    try:
        if str(app_dir) not in sys.path:
            sys.path.insert(0, str(app_dir))
        # pandas·matplotlib·docx 등 첫 화면이 부르는 모듈 (화면 스크립트와 같은 sys.modules를 씀)
        import views.ask
        import views.result  # noqa: F401
    except Exception as e:
        print(f"[오름] 미리 불러오기를 건너뜁니다: {type(e).__name__}")
    try:
        import streamlit

        for f in (Path(streamlit.__file__).parent / "static").rglob("*"):
            if f.is_file():
                f.read_bytes()  # 브라우저가 처음 받아 갈 화면 파일 (OS 캐시에 올림)
    except OSError:
        pass


AI_LIBS = ("anthropic", "openai")  # oreum/llm이 키가 생긴 뒤에야 부르는 모듈


def _import_all(names=AI_LIBS) -> list[str]:
    """모듈을 차례로 불러옵니다. 불러온 이름을 돌려줌. 없거나 깨진 모듈은 건너뜀 (오름은 그대로 켜짐)."""
    import importlib

    done = []
    for name in names:
        try:
            importlib.import_module(name)
        except Exception:
            continue
        done.append(name)
    return done


def preload_ai(names=AI_LIBS) -> threading.Thread:
    """AI 라이브러리를 뒤에서 미리 불러옵니다 (서버를 켜는 것과 함께, 기다리지 않음).

    오름은 AI 키가 생긴 뒤에야 이 모듈들을 부릅니다 (oreum/llm.make_client). 그래서 «키 저장»을 처음
    누른 실행이 화면을 그리기도 전에 anthropic을 불러오느라 서버가 3초 묶였고 (패키지 3.7 실측: 처음 2.97초,
    두 번째 0.17초), 느린 PC에서는 화면이 «응답 없음»처럼 굳어 보였음 (2026-11-19 팀 점검).
    뒤에서 돌리므로 첫 화면이 뜨는 시간은 그대로이고, 다 불러오기 전에 키를 넣으면 남은 만큼만 기다립니다.
    """
    t = threading.Thread(target=_import_all, args=(names,), name="oreum-preload-ai", daemon=True)
    t.start()
    return t


WINDOW_TITLE = "오름 서버 - 닫지 마세요"  # 안내 글(loading.html·사용설명서)이 이 이름으로 부름
INTRO = (
    "[오름] 시작합니다. 브라우저에 «불러오고 있습니다» 화면이 뜨고, 준비되면 오름으로 바뀝니다.",
    "[오름] 이 창이 오름 서버입니다. 오름을 쓰는 동안 닫지 마세요. 끝낼 때 이 창을 닫으면 됩니다.",
    "[오름] 처음 실행할 때는 PC 사양에 따라 준비하는 데 최대 3분까지 걸릴 수 있습니다.",
)


def set_title(title: str = WINDOW_TITLE) -> bool:
    """서버 창 제목. start.bat에서 하던 것을 옮김: bat에 한글을 두면 cmd가 줄을 잘못 읽어
    «'치하는' is not recognized…» 같은 오류를 냈음 (2026-11-10). Windows가 아니면 하지 않음."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.kernel32.SetConsoleTitleW(title))


def main() -> int:
    set_title()
    for line in INTRO:
        print(line)
    print("[오름] 준비하는 중입니다. 브라우저의 «불러오고 있습니다» 화면이 곧 오름으로 바뀝니다.")
    clear_port_file()
    port = free_port()  # 미리 불러오기보다 먼저: loading.html이 그동안 이 포트만 기다리게
    if port is None:
        print(f"[오름] {PORTS.start}~{PORTS.stop - 1}번 포트를 모두 다른 프로그램이 쓰고 있습니다.")
        print("[오름] 켜 둔 오름 창이나 다른 프로그램을 닫고 start.bat을 다시 실행해 주세요.")
        return 1
    write_port_file(port)
    warm_up()
    preload_ai()  # 서버가 뜨는 동안 뒤에서 (키 저장 때 멈추지 않게)
    if port != PORTS.start:
        print(f"[오름] {PORTS.start}번 포트를 다른 프로그램이 쓰고 있어 {port}번 포트로 엽니다.")
    print(f"[오름] 주소: http://127.0.0.1:{port}")
    from streamlit.web import cli

    sys.argv = streamlit_argv(port)
    return cli.main()


def streamlit_argv(port: int) -> list[str]:
    """패키지에서 Streamlit을 띄우는 인자.

    파일 감시(코드를 고치면 다시 불러오는 개발용 기능)를 끕니다 (2026-11-10).
    패키지는 lib/가 PYTHONPATH에 있어 Streamlit이 자기 자신을 포함한 수천 개 파일을 감시하고,
    그중 하나라도 «바뀌었다»는 알림이 오면 감시 중인 모듈을 모두 메모리에서 지웁니다.
    1.3 점검에서 그 뒤 화면이 «계획 확인»에 반응하지 않았음
    (오류 끝: «NameError: name 'sys' is not defined»). 사용자는 코드를 고치지 않으므로 잃는 것이 없습니다.
    개발 서버(uv run streamlit run)는 이 함수를 거치지 않아 그대로 감시합니다.
    """
    return [
        "streamlit", "run", str(ROOT / "app" / "main.py"),
        "--server.port", str(port),
        "--server.fileWatcherType", "none",
        "--server.runOnSave", "false",
    ]  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
