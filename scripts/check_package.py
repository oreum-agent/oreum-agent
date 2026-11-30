"""만든 패키지(dist/oreum-<번호>/)를 넘기기 전에 자동으로 검사합니다.

build_package.py가 zip을 만든 뒤 마지막 단계로 부릅니다. 문제가 있으면 그 zip을 지우고 멈춥니다.
이미 만든 패키지를 따로 검사할 수도 있습니다.

    uv run python scripts/check_package.py dist/oreum-1.6
    uv run python scripts/check_package.py dist/oreum-1.6 --no-run   # 서버를 띄우지 않고 파일만
    uv run python scripts/check_package.py dist/oreum-1.6 --no-bat   # start.bat은 돌리지 않음

왜 만들었나 (2026-11-11 설계 점검, docs/설계_점검_2026-11-11.md):
시험 670개는 개발 환경과 부품만 보고, 만든 패키지 그 자체를 보는 자동 장치가 없었습니다. 그래서
- 옛 안내 문구가 패키지에 남고 (1.5, «지난 결과»)
- 패키지의 화면 파일이 uv 캐시·개발 환경과 하드링크로 이어지고
- 패키지에서만 켜져 있던 파일 감시 때문에 화면이 멈추는
문제를 모두 사람이 패키지를 풀어 써 보다가 찾았습니다. 여기서 보는 것은 그 사고들입니다.

보는 것
1. 파일: 있어야 할 파일이 있고, 들어가면 안 되는 파일(.env, runs, 캐시, 시험, 지난 실행의 포트 파일)이 없는지
2. 화면 파일(lib/streamlit/static/index.html): 첫 화면 가림막과 서버 꺼짐 안내가 한 번씩 들어 있고,
   내용이 지금 packaging/의 원본과 같은지, 다른 곳과 하드링크로 이어져 있지 않은지
3. start.bat: packaging/의 원본과 같고, 영어·숫자만이고, 줄 끝이 CRLF인지
4. 실행기: 파일 감시를 끄는지
5. 실행: 패키지의 python으로 start.bat과 같은 방식으로 서버를 띄워, 첫 화면과 오름만 가진 그림이 받아지는지
   그리고 패키지 안 가장 긴 경로가 MAX_INNER_PATH자를 넘지 않는지 (넘으면 조금만 깊은 폴더에 풀어도 안 풀림)
6. start.bat 실제 실행 (2026-11-12, 설계 점검 B5): cmd로 start.bat을 그대로 돌림.
   - python 폴더가 없는 폴더에서: 한국어 안내가 깨지지 않고 나오고 종료 코드 1로 끝나는지
   - 패키지 폴더에서: 옛 포트 파일을 지우고 서버가 뜨는지, cmd가 줄을 잘못 읽은 오류가 없는지
   이 단계는 start.bat이 하는 그대로 브라우저에 «불러오고 있습니다» 탭을 하나 엽니다 (--no-bat으로 끔).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"

NEED = [
    "start.bat", "loading.html", "start_error.txt", "start_stopped.txt",
    "python/python.exe", "app/launch.py", "app/main.py", "app/static/oreum-ping.png",
    "lib/streamlit/static/index.html", "oreum/pipeline.py", "rules.yaml",
    "data/hub/pop_daily.csv.gz", "data/hub/pop_cn_daily.csv.gz", "data/hub/pop_fs_daily.csv.gz",
    "data/hub/pop_fl_daily.csv.gz",
    "data/hub/manifest.json",
    ".streamlit/config.toml", "사용설명서.md",
]  # fmt: skip
# 들어가면 안 되는 것. loading_port.js는 실행할 때 생기는 파일이라 패키지에 있으면 지난 실행의 포트를 가리킴
FORBID = [
    ".env", "keys.lock", "runs", "data/cache", "tests", "refdata", ".git", ".venv", "loading_port.js",
    "CLAUDE.md",
]  # fmt: skip
BLOCKS = {
    "oreum-first-load": ("style", PACKAGING / "first_load.css"),
    "oreum-server-closed": ("script", PACKAGING / "server_closed.js"),
}
WATCHER_OFF = '"--server.fileWatcherType", "none"'
# Windows는 전체 경로가 259자를 넘는 파일을 풀지 못합니다 (긴 경로 설정을 켜지 않은 보통 PC).
# 패키지 안 가장 긴 경로(«oreum-<번호>/…»)가 160자면 푸는 폴더 경로가 98자까지 안전합니다.
# 1.6은 154자(104자까지 안전)였음: 다운로드 폴더 약 46자, OneDrive 바탕화면 약 60자 (2026-11-12 실측).
WINDOWS_MAX_PATH = 259
MAX_INNER_PATH = 160
# cmd가 bat의 줄을 잘못 읽었을 때 찍는 말 (영어·한국어 Windows). 2026-11-10 «'치하는' is not recognized…»
CMD_ERRORS = (
    "is not recognized", "내부 또는 외부 명령", "syntax of the command", "명령 구문",
    "was unexpected at this time", "예상되지 않았습니다", "cannot find the path", "경로를 찾을 수 없습니다",
)  # fmt: skip


def _same_text(a: str, b: str) -> bool:
    """줄 끝(CRLF·LF)만 다른 것은 같다고 봅니다."""
    return a.replace("\r\n", "\n").strip() == b.replace("\r\n", "\n").strip()


def file_problems(root: Path) -> list[str]:
    """있어야 할 파일과 들어가면 안 되는 파일."""
    out = [f"있어야 할 파일이 없습니다: {n}" for n in NEED if not (root / n).exists()]
    out += [f"들어가면 안 되는 것이 있습니다: {n}" for n in FORBID if (root / n).exists()]
    return out


def index_problems(root: Path, blocks: dict | None = None) -> list[str]:
    """화면 파일에 넣은 덩어리가 한 번씩, 원본과 같은 내용으로 들어 있고, 하드링크가 아닌지."""
    index = root / "lib" / "streamlit" / "static" / "index.html"
    if not index.exists():
        return []  # file_problems가 알림
    out = []
    html = index.read_bytes().decode("utf-8")
    for block_id, (tag, source) in (blocks or BLOCKS).items():
        found = re.findall(rf'<{tag} id="{block_id}">\r?\n(.*?)</{tag}>', html, re.S)
        if len(found) != 1:
            out.append(f"화면 파일에 {block_id} 덩어리가 {len(found)}개입니다 (1개여야 함)")
        elif not _same_text(found[0], source.read_text(encoding="utf-8")):
            out.append(
                f"화면 파일의 {block_id} 내용이 {source.name}과 다릅니다 (옛 내용이 남았을 수 있음). "
                "패키지를 다시 묶어 주세요"
            )
    links = os.stat(index).st_nlink
    if links != 1:
        out.append(
            f"화면 파일이 다른 {links - 1}곳과 하드링크로 이어져 있습니다. "
            "패키지에서 고치면 uv 캐시나 개발 환경의 파일까지 바뀝니다"
        )
    return out


def start_bat_problems(root: Path) -> list[str]:
    bat = root / "start.bat"
    if not bat.exists():
        return []
    raw = bat.read_bytes()
    out = []
    if raw != (PACKAGING / "start.bat").read_bytes():
        out.append("start.bat이 packaging/start.bat과 다릅니다")
    bad = [i for i, line in enumerate(raw.splitlines(), 1) if any(b > 0x7F for b in line)]
    if bad:
        out.append(f"start.bat에 영어·숫자가 아닌 글자가 있습니다 (줄 {bad}). cmd가 줄을 잘못 읽습니다")
    if b"\n" in raw.replace(b"\r\n", b""):
        out.append("start.bat의 줄 끝이 CRLF가 아닙니다")
    return out


def launcher_problems(root: Path) -> list[str]:
    launch = root / "app" / "launch.py"
    if launch.exists() and WATCHER_OFF not in launch.read_text(encoding="utf-8"):
        return ["실행기(app/launch.py)가 파일 감시를 끄지 않습니다. 패키지에서는 화면이 멈출 수 있습니다"]
    return []


def longest_inner_path(root: Path) -> tuple[int, str]:
    """패키지 안 가장 긴 경로의 글자 수와 그 경로 (zip에 들어가는 꼴: «oreum-<번호>/lib/…»)."""
    best = (0, "")
    for p in root.rglob("*"):
        rel = f"{root.name}/{p.relative_to(root).as_posix()}"
        if len(rel) > best[0]:
            best = (len(rel), rel)
    return best


def path_problems(root: Path, limit: int = MAX_INNER_PATH) -> list[str]:
    """깊은 폴더에 풀면 일부 파일이 풀리지 않는 문제 (2026-11-12: 125자 폴더에 풀다 실패)."""
    n, rel = longest_inner_path(root)
    if n <= limit:
        return []
    safe = WINDOWS_MAX_PATH - 1 - n
    return [
        f"패키지 안 가장 긴 경로가 {n}자입니다 (기준 {limit}자). 푸는 폴더 경로가 {safe}자를 넘으면 "
        f"일부 파일이 풀리지 않습니다: {rel}"
    ]


def static_problems(root: Path) -> list[str]:
    """서버를 띄우지 않고 파일만 보는 검사."""
    return [
        *file_problems(root),
        *index_problems(root),
        *start_bat_problems(root),
        *launcher_problems(root),
        *path_problems(root),
    ]


def _get(url: str, timeout: float = 2.0) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (urllib.error.URLError, OSError):
        return 0, ""


def _read_port(port_file: Path) -> int | None:
    """실행기가 쓴 loading_port.js에서 포트를 읽습니다 (아직 없거나 쓰는 중이면 None)."""
    try:
        m = re.search(r"port:\s*(\d+)", port_file.read_text(encoding="utf-8"))
    except OSError:
        return None
    return int(m.group(1)) if m else None


def run_problems(root: Path, timeout: float = 120.0) -> tuple[list[str], float | None]:
    """패키지의 python으로 start.bat과 같은 방식으로 서버를 띄워 봅니다. (문제 목록, 응답까지 걸린 초)."""
    python = root / "python" / "python.exe"
    if not python.exists() or not (root / "app" / "launch.py").exists():
        return [], None  # file_problems가 알림
    port_file = root / "loading_port.js"
    port_file.unlink(missing_ok=True)
    before = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    env = {**os.environ, "PYTHONPATH": f"{root / 'lib'};{root}{os.sep}", "PYTHONNOUSERSITE": "1",
           "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}  # fmt: skip
    out: list[str] = []
    seconds = None
    with tempfile.TemporaryFile() as log:
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            [str(python), str(root / "app" / "launch.py")], cwd=root, env=env, stdout=log,
            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            port = None
            while time.perf_counter() - t0 < timeout and proc.poll() is None:
                if port is None:
                    port = _read_port(port_file)
                if port is not None:
                    status, _ = _get(f"http://127.0.0.1:{port}/app/static/oreum-ping.png")
                    if status == 200:
                        seconds = time.perf_counter() - t0
                        break
                time.sleep(0.3)
            if seconds is None:
                why = (
                    "서버가 스스로 꺼졌습니다"
                    if proc.poll() is not None
                    else f"{timeout:.0f}초 안에 응답이 없습니다"
                )
                log.seek(0)
                tail = log.read().decode("utf-8", errors="replace").strip().splitlines()[-8:]
                out.append("패키지의 서버가 뜨지 않았습니다: " + why + "\n    " + "\n    ".join(tail))
            else:
                status, page = _get(f"http://127.0.0.1:{port}/")
                if status != 200:
                    out.append(f"첫 화면이 받아지지 않습니다 (응답 {status})")
                for block_id in BLOCKS:
                    if page and f'id="{block_id}"' not in page:
                        out.append(f"서버가 보내는 첫 화면에 {block_id} 덩어리가 없습니다")
                status, body = _get(f"http://127.0.0.1:{port}/_stcore/health")
                if status != 200 or body.strip() != "ok":
                    out.append(f"서버 상태 확인이 «ok»가 아닙니다 (응답 {status})")
                log.seek(0)
                if "Traceback" in log.read().decode("utf-8", errors="replace"):
                    out.append("서버 창에 오류(Traceback)가 찍혔습니다")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            port_file.unlink(missing_ok=True)
    after = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    left = sorted(after - before)
    if left:  # 띄우기만 했는데 패키지 폴더에 파일이 생기면, 넘긴 뒤 첫 실행에서도 같은 일이 생김
        out.append(f"서버를 띄우기만 했는데 패키지 폴더에 파일이 {len(left)}개 생겼습니다: {left[:5]}")
    return out, seconds


def _cmd_errors(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if any(e in line for e in CMD_ERRORS)]


def missing_python_verdict(returncode: int, stdout: bytes, stderr: bytes, guide: str) -> list[str]:
    """python 폴더가 없는 폴더에서 start.bat을 돌린 결과를 판정합니다 (guide = start_error.txt의 글)."""
    out = []
    shown = stdout.decode("utf-8", errors="replace")
    if returncode != 1:
        out.append(f"python 폴더가 없을 때 start.bat의 종료 코드가 1이 아닙니다 ({returncode})")
    lost = [line for line in guide.splitlines() if line.strip() and line.strip() not in shown]
    if lost:
        out.append(f"python 폴더가 없을 때 한국어 안내가 그대로 나오지 않습니다 (빠진 줄 {len(lost)}개)")
    errors = _cmd_errors(shown + "\n" + stderr.decode("utf-8", errors="replace"))
    if errors:
        out.append("python 폴더가 없을 때 start.bat에서 cmd 오류가 났습니다: " + " / ".join(errors[:3]))
    return out


def bat_missing_python_problems(root: Path) -> list[str]:
    """이름에 한글·공백·괄호가 든 빈 폴더에 start.bat과 안내 글만 두고 실제로 돌립니다 (브라우저 안 열림)."""
    with tempfile.TemporaryDirectory(prefix="오름 시험 (1) ") as tmp:
        work = Path(tmp)
        for name in ("start.bat", "start_error.txt"):
            shutil.copy2(root / name, work / name)
        try:
            r = subprocess.run(
                ["cmd.exe", "/c", str(work / "start.bat")], cwd=work, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=30,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return ["python 폴더가 없을 때 start.bat이 30초 안에 끝나지 않습니다"]
        guide = (root / "start_error.txt").read_text(encoding="utf-8")
        return missing_python_verdict(r.returncode, r.stdout, r.stderr, guide)


def bat_run_problems(root: Path, timeout: float = 120.0) -> list[str]:
    """패키지의 start.bat을 cmd로 그대로 돌려 서버가 뜨는지 봅니다. 브라우저 탭이 하나 열립니다."""
    port_file = root / "loading_port.js"
    stale = 1  # 지난 실행이 남긴 포트 파일 흉내. start.bat이 지워야 함
    port_file.write_text(f"window.OREUM_LAUNCH = {{port: {stale}, startedAt: 0}};\n", encoding="utf-8")
    out: list[str] = []
    with tempfile.TemporaryFile() as log:
        t0 = time.perf_counter()
        proc = subprocess.Popen(  # 다른 폴더에서 부름: start.bat이 자기 폴더로 옮겨 가는지도 봄
            ["cmd.exe", "/c", str(root / "start.bat")], cwd=tempfile.gettempdir(), stdout=log,
            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            up = False
            while time.perf_counter() - t0 < timeout and proc.poll() is None:
                port = _read_port(port_file)
                if port not in (None, stale):
                    status, _ = _get(f"http://127.0.0.1:{port}/app/static/oreum-ping.png")
                    if status == 200:
                        up = True
                        break
                time.sleep(0.3)
            if not up:
                why = (
                    "start.bat이 스스로 끝났습니다"
                    if proc.poll() is not None
                    else f"{timeout:.0f}초 안에 응답이 없습니다"
                )
                out.append("start.bat으로 켠 서버가 뜨지 않았습니다: " + why)
        finally:
            # cmd만 끄면 그 아래 python(서버)이 남으므로 딸린 것까지 끔
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            port_file.unlink(missing_ok=True)
        log.seek(0)
        text = log.read().decode("utf-8", errors="replace")
    errors = _cmd_errors(text)
    if errors:
        out.append("start.bat에서 cmd 오류가 났습니다: " + " / ".join(errors[:3]))
    if "Traceback" in text:
        out.append("start.bat으로 켠 서버 창에 오류(Traceback)가 찍혔습니다")
    if "[오름] 시작합니다" not in text:
        out.append("start.bat으로 켠 서버 창에 한국어 안내(«[오름] 시작합니다…»)가 그대로 나오지 않습니다")
    if out:
        out.append("    서버 창 끝부분:\n    " + "\n    ".join(text.strip().splitlines()[-8:]))
    return out


def bat_problems(root: Path) -> list[str]:
    """start.bat을 실제로 돌리는 검사 둘. Windows에서만 됩니다."""
    if os.name != "nt":
        return ["start.bat 실행 검사는 Windows에서만 할 수 있습니다 (--no-bat으로 끌 수 있음)"]
    return [*bat_missing_python_problems(root), *bat_run_problems(root)]


def check_package(root: Path, run: bool = True, bat: bool = True) -> list[str]:
    """패키지 폴더의 문제 목록 (없으면 빈 목록). 파일 검사에서 걸리면 서버는 띄우지 않고,
    서버가 뜨지 않으면 start.bat은 돌리지 않습니다."""
    root = root.resolve()  # 상대 경로로 받으면 서버를 그 폴더에서 띄울 때 경로가 두 번 겹침
    problems = static_problems(root)
    longest = longest_inner_path(root)[0]
    print(f"가장 긴 경로 {longest}자: 푸는 폴더 경로가 {WINDOWS_MAX_PATH - 1 - longest}자 이하면 다 풀립니다")
    if run and not problems:
        more, seconds = run_problems(root)
        problems += more
        if seconds is not None:
            print(f"패키지 서버가 {seconds:.1f}초 만에 응답했습니다")
        if bat and not more:
            problems += bat_problems(root)
            if not problems:
                print("start.bat을 실제로 실행해 서버가 뜨는 것을 확인했습니다 (열린 탭은 닫아도 됨)")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("package", type=Path, help="패키지 폴더 (예: dist/oreum-1.6)")
    ap.add_argument("--no-run", action="store_true", help="서버를 띄우지 않고 파일만 검사")
    ap.add_argument("--no-bat", action="store_true", help="start.bat을 실제로 돌리지 않음")
    args = ap.parse_args()
    if not args.package.is_dir():
        sys.exit(f"폴더가 없습니다: {args.package}")
    problems = check_package(args.package.resolve(), run=not args.no_run, bat=not args.no_bat)
    if problems:
        sys.exit("패키지 검사에서 걸렸습니다:\n" + "\n".join(f"- {p}" for p in problems))
    print("패키지 검사 통과")


if __name__ == "__main__":
    main()
