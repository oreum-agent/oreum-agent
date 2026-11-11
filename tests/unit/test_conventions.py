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


def test_시험은_이_PC의_실제_키를_읽지_않는다():
    """키가 있는 개발 PC에서 화면 시험 16개가 건너뛰어졌음 (2026-11-11 설계 점검).
    tests/conftest.py의 _no_real_env가 모든 시험에 빈 .env를 보여 줍니다."""
    from oreum import config
    from oreum.data.hub import hub_key
    from oreum.llm import make_client

    assert make_client() is None and make_client("openai") is None and hub_key() is None
    assert all(config.read_env(name) is None for name in config.KEY_NAMES)


def test_시험을_환경에_따라_건너뛰지_않는다():
    """«키가 있으면 건너뜀» 한 줄이 복사되어 14곳이 됐고, 주 경로 시험이 개발 PC에서 돌지 않았음.
    환경이 필요하면 건너뛰지 말고 시험 안에서 그 환경을 만듭니다 (conftest, monkeypatch)."""
    from oreum.config import ROOT

    bad = [
        f"{f.relative_to(ROOT).as_posix()}:{i}"
        for f in sorted((ROOT / "tests").rglob("*.py"))
        if f.name != "test_conventions.py"
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if "skipif(" in line and ("make_client" in line or "read_env" in line or "environ" in line)
    ]
    assert bad == []


def test_계획은_한_곳에서만_바꾼다():
    """ss.draft·ss.check를 바꾸는 자리마다 지우는 목록이 달라, 앞 계획의 파일 확인이 새 계획에 남았음
    (2026-11-11 설계 점검 A3·A4). app/views/state.py의 set_plan·drop_plan만 바꿉니다."""
    assign = re.compile(r"""ss\.(draft|check)\b[^=\n]*=(?!=)|ss\[["'](draft|check)["']\]\s*=(?!=)""")
    pop = re.compile(r"""ss\.pop\(\s*["'](draft|check)["']|del ss\[["'](draft|check)["']\]""")
    bad = [
        f"{p.relative_to(ROOT)}:{i}"
        for p in (ROOT / "app").rglob("*.py")
        if p.name != "state.py"
        for i, line in enumerate(_read(p).splitlines(), 1)
        if assign.search(line) or pop.search(line)
    ]
    assert not bad, f"계획은 views/state.py의 함수로만 바꿉니다: {bad}"


def test_AI_실행기는_모델의_회사에_맞는_클라이언트를_쓴다():
    """실행기가 make_client()로 늘 Anthropic 클라이언트를 만들면 --model에 GPT를 줄 때 첫 호출에서 실패함
    (2026-11-11 OpenAI 경로를 처음 실제로 돌리다 네 실행기 모두에서 확인). tests/llm_opts.client를 씀."""
    import re

    bad = [
        str(p.relative_to(ROOT))
        for p in (ROOT / "tests").rglob("run_*.py")
        if re.search(r"make_client\(\s*\)", p.read_text(encoding="utf-8"))
    ]
    assert not bad, bad
