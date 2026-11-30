"""출처와_라이선스.md의 «오픈소스 패키지» 표를 requirements.lock에서 다시 만듭니다.

제출 zip에 함께 묶이는 패키지 전부(버전 고정)와 라이선스를 적습니다
(NFR-18: 사용 AI·오픈소스·데이터 출처 명시).
라이선스는 설치된 패키지의 메타데이터에서 읽고,
메타데이터에 라이선스 전문만 들어 있는 패키지는 OVERRIDES로 적습니다.
패키지를 바꾸면(uv.lock → requirements.lock) 이 스크립트를 다시 돌립니다.
표와 lock이 어긋나면 시험이 실패합니다.

    uv run python scripts/build_notice.py
"""

from __future__ import annotations

import importlib.metadata as md
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTICE = ROOT / "출처와_라이선스.md"
LOCK = ROOT / "requirements.lock"
START, END = "<!-- packages:start -->", "<!-- packages:end -->"

# 메타데이터의 License 칸에 전문이 들어 있거나 비어 있는 패키지 (각 패키지 LICENSE 파일로 확인)
OVERRIDES = {
    "altair": "BSD-3-Clause",
    "contourpy": "BSD-3-Clause",
    "cycler": "BSD-3-Clause",
    "itsdangerous": "BSD-3-Clause",
    "jinja2": "BSD-3-Clause",
    "kiwisolver": "BSD-3-Clause",
    "matplotlib": "matplotlib License (PSF 기반)",
    "protobuf": "BSD-3-Clause",
}
CLASSIFIERS = {
    "MIT License": "MIT",
    "BSD License": "BSD",
    "Apache Software License": "Apache-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
}


def locked() -> list[tuple[str, str]]:
    """requirements.lock의 (이름, 버전)."""
    out = []
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", line)
        if m:
            out.append((m.group(1).lower(), m.group(2)))
    return out


def license_of(name: str) -> str:
    if name in OVERRIDES:
        return OVERRIDES[name]
    meta = md.metadata(name)
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) <= 40:
        return text
    for c in meta.get_all("Classifier") or []:
        if c.startswith("License ::"):
            return CLASSIFIERS.get(c.split("::")[-1].strip(), c.split("::")[-1].strip())
    raise SystemExit(f"{name}: 라이선스를 메타데이터에서 찾지 못했습니다. OVERRIDES에 적어 주세요.")


def table() -> str:
    rows = ["| 패키지 | 버전 | 라이선스 |", "| --- | --- | --- |"]
    for name, ver in locked():
        try:
            installed = md.version(name)
        except md.PackageNotFoundError:
            raise SystemExit(f"{name}이 설치돼 있지 않습니다. uv sync 후 다시 실행해 주세요.") from None
        if installed != ver:
            raise SystemExit(f"{name}: lock은 {ver}, 설치본은 {installed}. uv sync 후 다시 실행해 주세요.")
        rows.append(f"| {name} | {ver} | {license_of(name)} |")
    return "\n".join(rows)


def main() -> None:
    text = NOTICE.read_text(encoding="utf-8")
    if START not in text or END not in text:
        sys.exit(f"{NOTICE.name}에 {START} / {END} 표시가 없습니다.")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    NOTICE.write_text(f"{head}{START}\n{table()}\n{END}{tail}", encoding="utf-8", newline="\n")
    print(f"{NOTICE.name}: 패키지 {len(locked())}개")


if __name__ == "__main__":
    main()
