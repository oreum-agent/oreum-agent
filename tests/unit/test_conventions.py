"""컨벤션을 코드로 지킵니다 (CONTRIBUTING.md 4·5·7장)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_CODE = [p for d in ("oreum", "app") for p in (ROOT / d).rglob("*.py")]


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_앱_코드가_scripts나_experiments를_import하지_않는다():
    pattern = re.compile(r"^\s*(from|import)\s+(scripts|experiments)\b", re.M)
    bad = [str(p.relative_to(ROOT)) for p in APP_CODE if pattern.search(_read(p))]
    assert not bad, f"scripts/·experiments/를 import하면 안 됩니다: {bad}"


def test_데이터_샘플_출력_코드가_없다():
    pattern = re.compile(r"\.head\(|\.tail\(|print\(\s*df|\.sample\(|\.to_string\(")
    bad = [str(p.relative_to(ROOT)) for p in APP_CODE if pattern.search(_read(p))]
    assert not bad, f"데이터 행을 출력하는 코드는 금지입니다: {bad}"


def test_모델명을_코드에_직접_쓰지_않는다():
    pattern = re.compile(r"claude-(haiku|sonnet|opus|fable)-\d")
    bad = [str(p.relative_to(ROOT)) for p in APP_CODE if pattern.search(_read(p))]
    assert not bad, f"모델명은 rules.yaml에서만 읽습니다: {bad}"


def test_화면_문구는_가운뎃점이나_대시로_항목을_잇지_않는다():
    """frontend-design 점검(2026-11-06): «A · B · C», «항목 — 값» 꼴은 만들어진 화면 티가 나서 문장으로 씀.
    «AI·허브»처럼 띄어쓰기 없는 가운뎃점은 낱말 묶음이라 괜찮음."""
    import ast

    from oreum.config import ROOT

    src = (ROOT / "oreum" / "report" / "messages.py").read_text(encoding="utf-8")
    bad = [
        (n.lineno, n.value)
        for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and (" \u00b7 " in n.value or " \u2014 " in n.value)
    ]
    assert bad == []
