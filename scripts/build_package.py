"""제출·센터 PC용 패키지(zip)를 만듭니다. 새로 내려받는 파일은 없습니다.

- python/  : uv가 설치한 독립 실행형 CPython 3.11 (설치 없이 폴더째 실행)을 복사
- lib/     : requirements.lock의 패키지를 uv 캐시에서 오프라인(--offline)으로 설치
- 앱       : app/, oreum/, data/(hub·ref·synthetic), spec_dict.json, rules.yaml, .streamlit/,
             README.md, 사용설명서.md, 출처와_라이선스.md
- start.bat: 더블클릭으로 실행 (관리자 권한·인터넷 불필요)

넣지 않는 것: .env·keys.lock(키), data/cache/, runs/, refdata/(센터 명세 원본), tests/, 개발 도구.
마지막에 키 모양 문자열과 금지 파일이 없는지 검사하고, 걸리면 zip을 만들지 않습니다.

패키지 번호 (2026-11-06 규칙): 앱 버전(oreum.__version__)과 따로, 묶을 때마다 dist/의 가장 큰 번호에서
0.1씩 올립니다 (0.1 → 0.2 → … → 0.9 → 1.0 → 1.1). 이름은 oreum-<번호>.zip, 안의 폴더도 oreum-<번호>/.
dist/에는 zip을 최근 3개까지만 두고, 넘으면 가장 오래된 번호의 zip과 그 폴더를 지웁니다.

사용 예:
    uv run python scripts/build_package.py            # dist/oreum-<번호>/ 과 dist/oreum-<번호>.zip
    uv run python scripts/build_package.py --list     # 앱 부분에 들어갈 파일 목록만
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KEEP = 3  # dist/에 남길 zip 수
PACKAGE = re.compile(r"^oreum-(\d+)\.(\d)\.zip$")

INCLUDE = [
    "app", "oreum", "data/hub", "data/ref", "data/synthetic", "spec_dict.json", "rules.yaml",
    ".streamlit/config.toml", "README.md", "사용설명서.md", "출처와_라이선스.md", "requirements.lock",
]  # fmt: skip
FORBIDDEN = re.compile(r"(^|/)(\.env|keys\.lock|runs|cache|refdata|tests|\.git|\.venv)(/|$)")
SKIP = re.compile(r"(__pycache__|\.pyc$|\.gitkeep$)")
KEY_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),  # Anthropic 키
    re.compile(r"sk-proj-[A-Za-z0-9_-]{10,}"),  # OpenAI 프로젝트 키
    # 값이 든 키 줄
    re.compile(r"(?i)(JEJU_HUB_KEY|ANTHROPIC_API_KEY|OPENAI_API_KEY|DATA_GO_KR_KEY)\s*=\s*\S{8,}"),
]
PYTHON_SKIP = {"Lib/test", "Lib/idlelib", "Lib/site-packages", "include", "libs"}  # 실행에 필요 없는 큰 폴더


def app_files() -> list[Path]:
    """앱 부분에 들어갈 파일 (프로젝트 기준 상대 경로)."""
    out = []
    for item in INCLUDE:
        p = ROOT / item
        files = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file())
        for f in files:
            rel = f.relative_to(ROOT).as_posix()
            if not SKIP.search(rel):
                out.append(Path(rel))
    return out


def check(files: list[Path]) -> list[str]:
    """금지 파일·키 모양 문자열 검사. 문제 목록을 돌려줍니다 (값은 적지 않음)."""
    problems = [f"금지 경로: {f.as_posix()}" for f in files if FORBIDDEN.search(f.as_posix())]
    for f in files:
        if f.suffix.lower() in {".py", ".md", ".yaml", ".toml", ".json", ".lock", ".txt", ".bat", ".csv"}:
            text = (ROOT / f).read_text(encoding="utf-8", errors="ignore")
            if any(p.search(text) for p in KEY_PATTERNS):
                problems.append(f"키로 보이는 문자열: {f.as_posix()}")
    return problems


def base_python() -> Path:
    """uv가 설치한 CPython 3.11의 설치 폴더 (가상환경이 아니라 원본)."""
    out = subprocess.run(
        [sys.executable, "-c", "import sys; print(sys.base_prefix)"],
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(out.stdout.strip()).resolve()


def copy_python(dst: Path) -> None:
    src = base_python()

    def ignore(folder: str, names: list[str]) -> list[str]:
        rel = Path(folder).resolve().relative_to(src).as_posix()
        return [n for n in names if f"{rel}/{n}".lstrip("./") in PYTHON_SKIP or n == "__pycache__"]

    shutil.copytree(src, dst, ignore=ignore)


def install_lib(python: Path, dst: Path) -> None:
    """lib/에 패키지를 설치합니다. 복사본으로 (--link-mode copy).

    uv는 기본으로 캐시 파일을 하드링크로 붙입니다. 그러면 add_first_load가 lib/의 index.html을 고칠 때
    uv 캐시·개발 환경(.venv)·전에 묶은 패키지의 같은 파일까지 함께 바뀌었고,
    다음 묶기에서는 «이미 들어 있음»으로 보고 옛 안내 문구가 그대로 남았음
    (2026-11-10, 1.5 점검에서 «지난 결과» 문구가 남아 있어 찾음).
    """
    subprocess.run(
        ["uv", "pip", "install", "--offline", "--no-deps", "--link-mode", "copy", "--python", str(python),
         "--target", str(dst), "-r", str(ROOT / "requirements.lock")],
        check=True,
    )  # fmt: skip


_OREUM_BLOCKS = re.compile(
    r'<style id="oreum-first-load">.*?</style>\r?\n?'
    r'|<script id="oreum-server-closed">.*?</script>\r?\n?',
    re.S,
)


def add_first_load(
    lib: Path,
    css: Path = ROOT / "packaging" / "first_load.css",
    js: Path = ROOT / "packaging" / "server_closed.js",
) -> Path:
    """Streamlit index.html <head>에 첫 화면 가림막(first_load.css)과
    서버 꺼짐 안내(server_closed.js)를 넣습니다.

    화면 안의 CSS(st.markdown)는 그 부품이 그려진 뒤에야 걸려서, 첫 실행에 반쯤 그린 화면이 그대로 보였음
    (2026-11-10). index.html에 넣으면 첫 화면부터 걸리고, 오름이 맨 끝 표시를 그리면 걷힙니다.
    서버 창을 닫으면 Streamlit이 영어 창(«Connection error»)을 띄워, 그 창의 글자를 한국어로 바꾸는
    스크립트도 같은 곳에 넣습니다 (2026-11-10).

    부를 때마다 전에 넣은 덩어리를 빼고 지금 파일 내용으로 다시 넣습니다 (한 번만, 늘 최신).
    쓰기 전에 파일을 지웠다 새로 만들어, 다른 곳과 하드링크로 이어져 있어도 그쪽은 바뀌지 않게 합니다.
    """
    index = lib / "streamlit" / "static" / "index.html"
    raw = index.read_bytes().decode("utf-8")
    html = _OREUM_BLOCKS.sub("", raw)
    if "</head>" not in html:
        raise SystemExit(f"{index}에 </head>가 없어 첫 화면 가림막을 넣지 못했습니다 (Streamlit 버전 확인)")
    add = (
        f'<style id="oreum-first-load">\n{css.read_text(encoding="utf-8")}</style>\n'
        f'<script id="oreum-server-closed">\n{js.read_text(encoding="utf-8")}</script>\n'
    )
    index.unlink()  # 하드링크를 끊음 (같은 내용을 가리키는 다른 파일은 그대로)
    index.write_bytes(html.replace("</head>", add + "</head>", 1).encode("utf-8"))  # 줄 끝도 그대로
    return index


def precompile(python: Path, dirs: list[Path]) -> None:
    """.pyc를 미리 만들어 둡니다. 깨끗한 PC의 첫 실행에서 수천 개 파일을 컴파일하느라 1분 가까이 걸리던 것.

    unchecked-hash: zip을 풀 때 파일 시각이 바뀌어도 다시 컴파일하지 않습니다 (내용은 zip 그대로라 안전).
    """
    subprocess.run(
        [str(python), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash",
         *map(str, dirs)],
        check=True,
    )  # fmt: skip


def packages(out: Path) -> list[tuple[int, int]]:
    """dist/에 있는 패키지 번호 (작은 것부터). oreum-0.3.zip → (0, 3)."""
    found = [PACKAGE.match(p.name) for p in out.glob("oreum-*.zip")]
    return sorted((int(m.group(1)), int(m.group(2))) for m in found if m)


def next_number(existing: list[tuple[int, int]]) -> tuple[int, int]:
    """다음 번호: 0.1씩 올리고 0.9 다음은 1.0. 처음이면 0.1."""
    if not existing:
        return (0, 1)
    major, minor = existing[-1]
    return (major + 1, 0) if minor == 9 else (major, minor + 1)


def label(number: tuple[int, int]) -> str:
    return f"{number[0]}.{number[1]}"


def prune(out: Path, keep: int = KEEP) -> list[str]:
    """zip을 최근 keep개만 남기고, 더 오래된 번호의 zip과 그 폴더를 지웁니다. 지운 이름 목록."""
    removed = []
    for number in packages(out)[:-keep]:  # 3개 이하면 빈 목록
        name = f"oreum-{label(number)}"
        (out / f"{name}.zip").unlink(missing_ok=True)
        if (out / name).is_dir():
            shutil.rmtree(out / name)
        removed.append(name)
    return removed


def verify(root: Path) -> list[str]:
    """만든 패키지를 검사합니다 (scripts/check_package.py). 문제 목록, 없으면 빈 목록.

    시험은 부품만 보고 만든 결과물은 보지 않아, 옛 안내 문구·하드링크·파일 감시 문제를 모두 사람이
    패키지를 풀어 써 보다가 찾았음 (2026-11-11 설계 점검). 묶을 때마다 여기서 자동으로 봅니다.
    """
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import check_package

    return check_package.check_package(root)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true", help="앱 부분 파일 목록만 출력")
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    args = ap.parse_args()

    files = app_files()
    problems = check(files)
    if args.list:
        print("\n".join(f.as_posix() for f in files))
        print(f"{len(files)}개 파일", "· 문제 없음" if not problems else f"· 문제 {len(problems)}개")
        return
    if problems:
        sys.exit("패키지를 만들지 않습니다:\n" + "\n".join(problems))

    args.out.mkdir(parents=True, exist_ok=True)
    name = f"oreum-{label(next_number(packages(args.out)))}"
    root = args.out / name
    if root.exists():
        shutil.rmtree(root)
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, root / f)
    shutil.copy2(ROOT / "packaging" / "start.bat", root / "start.bat")
    shutil.copy2(ROOT / "packaging" / "loading.html", root / "loading.html")
    # python 폴더가 없을 때 start.bat이 보여 줄 한국어 안내 (bat 안에는 한글을 두지 않음)
    shutil.copy2(ROOT / "packaging" / "start_error.txt", root / "start_error.txt")
    shutil.copy2(ROOT / "packaging" / "start_stopped.txt", root / "start_stopped.txt")
    print("Python 복사 중")
    copy_python(root / "python")
    print("패키지 설치 중 (오프라인)")
    install_lib(root / "python" / "python.exe", root / "lib")
    add_first_load(root / "lib")
    print("미리 컴파일 중 (첫 실행이 느리지 않게)")
    precompile(root / "python" / "python.exe", [root / "lib", root / "app", root / "oreum"])
    print("zip 만드는 중")
    zip_path = shutil.make_archive(str(args.out / name), "zip", root_dir=args.out, base_dir=name)
    size = Path(zip_path).stat().st_size / 1e6
    print("만든 패키지 검사 중 (파일, 화면 파일에 넣은 안내, 서버 띄워 보기)")
    problems = verify(root)
    if problems:  # 걸린 패키지는 넘기지 못하게 zip을 지움. 폴더는 살펴볼 수 있게 남김
        Path(zip_path).unlink()
        sys.exit(
            f"패키지 검사에서 걸려 {Path(zip_path).name}을 지웠습니다 (폴더 {name}은 남김):\n"
            + "\n".join(f"- {p}" for p in problems)
        )
    print(f"→ {Path(zip_path).relative_to(ROOT)} ({size:.0f}MB, 검사 통과)")
    for old in prune(args.out):
        print(f"오래된 패키지 지움: {old} (최근 {KEEP}개만 남김)")


if __name__ == "__main__":
    main()
