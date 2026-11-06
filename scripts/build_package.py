"""제출·센터 PC용 패키지(zip)를 만듭니다. 새로 내려받는 파일은 없습니다.

- python/  : uv가 설치한 독립 실행형 CPython 3.11 (설치 없이 폴더째 실행)을 복사
- lib/     : requirements.lock의 패키지를 uv 캐시에서 오프라인(--offline)으로 설치
- 앱       : app/, oreum/, data/(hub·ref·synthetic), spec_dict.json, rules.yaml, .streamlit/,
             README.md, 사용설명서.md, 출처와_라이선스.md
- start.bat: 더블클릭으로 실행 (관리자 권한·인터넷 불필요)

넣지 않는 것: .env(키), data/cache/, runs/, refdata/(센터 명세 원본), tests/, 개발 도구.
마지막에 키 모양 문자열과 금지 파일이 없는지 검사하고, 걸리면 zip을 만들지 않습니다.

사용 예:
    uv run python scripts/build_package.py            # dist/oreum-<버전>/ 과 dist/oreum-<버전>.zip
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

from oreum import __version__  # noqa: E402

INCLUDE = [
    "app", "oreum", "data/hub", "data/ref", "data/synthetic", "spec_dict.json", "rules.yaml",
    ".streamlit/config.toml", "README.md", "사용설명서.md", "출처와_라이선스.md", "requirements.lock",
]  # fmt: skip
FORBIDDEN = re.compile(r"(^|/)(\.env|runs|cache|refdata|tests|\.git|\.venv)(/|$)")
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
    subprocess.run(
        ["uv", "pip", "install", "--offline", "--no-deps", "--python", str(python), "--target", str(dst),
         "-r", str(ROOT / "requirements.lock")],
        check=True,
    )  # fmt: skip


def precompile(python: Path, dirs: list[Path]) -> None:
    """.pyc를 미리 만들어 둡니다. 깨끗한 PC의 첫 실행에서 수천 개 파일을 컴파일하느라 1분 가까이 걸리던 것.

    unchecked-hash: zip을 풀 때 파일 시각이 바뀌어도 다시 컴파일하지 않습니다 (내용은 zip 그대로라 안전).
    """
    subprocess.run(
        [str(python), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash",
         *map(str, dirs)],
        check=True,
    )  # fmt: skip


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

    name = f"oreum-{__version__}"
    root = args.out / name
    if root.exists():
        shutil.rmtree(root)
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, root / f)
    shutil.copy2(ROOT / "packaging" / "start.bat", root / "start.bat")
    shutil.copy2(ROOT / "packaging" / "loading.html", root / "loading.html")
    print("Python 복사 중")
    copy_python(root / "python")
    print("패키지 설치 중 (오프라인)")
    install_lib(root / "python" / "python.exe", root / "lib")
    print("미리 컴파일 중 (첫 실행이 느리지 않게)")
    precompile(root / "python" / "python.exe", [root / "lib", root / "app", root / "oreum"])
    print("zip 만드는 중")
    zip_path = shutil.make_archive(str(args.out / name), "zip", root_dir=args.out, base_dir=name)
    size = Path(zip_path).stat().st_size / 1e6
    print(f"→ {Path(zip_path).relative_to(ROOT)} ({size:.0f}MB)")


if __name__ == "__main__":
    main()
