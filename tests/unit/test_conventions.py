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


# 사용설명서가 «»로 부르지만 오름 화면의 글자가 아닌 것 (Windows의 이름, 설명서가 지은 이름, 예시)
MANUAL_NOT_ON_SCREEN = {
    "압축 풀기",  # Windows 탐색기
    "바로 가기 만들기",  # Windows 탐색기
    "파일 열기 - 보안 경고",  # Windows가 다른 PC에서 옮겨 온 파일을 실행할 때 띄우는 창 (2026-11-18)
    "실행",  # 그 창의 단추
    "속성",  # Windows 탐색기
    "차단 해제",  # zip 속성 창의 체크 칸
    "확인",  # 속성 창의 단추
    "오름 서버 창",  # 설명서가 «오름 서버 - 닫지 마세요» 창에 붙인 줄임 이름
    "데이터 · 지역 · 기간",  # 조회표의 칼럼 셋을 묶어 부른 말
    "41번 중 1번꼴",  # 숫자가 든 예시 (틀은 «{n}번 중 {k}번꼴»)
    "저장된 키 n개를 지워도 돼요",  # 숫자 자리를 n으로 적음 (틀은 «저장된 키 {n}개를 지워도 돼요»)
}


def test_사용설명서가_부르는_화면_이름이_실제_화면에_있다():
    """설명서는 «다시 묻기»로 고치라는데 단추 이름은 «계획 고치기»였음 (2026-11-11 설계 점검 B2).
    설명서가 «»로 부른 말이 앱·패키지의 글자에 그대로 있는지 봄. 화면 문구를 바꾸면 설명서도 여기서 걸림."""
    manual = _read(ROOT / "사용설명서.md")
    kinds = (".py", ".md", ".yaml", ".bat", ".txt", ".html", ".js", ".css")
    src = "".join(
        _read(p) for d in ("oreum", "app", "packaging") for p in (ROOT / d).rglob("*") if p.suffix in kinds
    )
    names = set(re.findall(r"«([^»]+)»", manual))
    assert len(names) >= 40, len(names)  # 뽑는 식이 깨져 빈 목록으로 통과하지 않게
    assert names >= MANUAL_NOT_ON_SCREEN, MANUAL_NOT_ON_SCREEN - names  # 안 쓰는 예외는 지움
    missing = sorted(n for n in names - MANUAL_NOT_ON_SCREEN if n.strip("… ") not in src)
    assert not missing, missing


# 화면 문구가 «»로 적었지만 화면의 이름이 아닌 것 (꼴을 보여 주는 예시)
MESSAGE_QUOTES_NOT_NAMES = {
    "고칠 것 있음 (날짜 확인 필요), 주의 (영리 목적 반출 제한)",
    "진행할 수 없습니다: 이유. 허브 사정. 할 수 있는 일…",
}


def test_화면_문구가_부르는_화면_이름이_실제_화면에_있다():
    """설정 칸 도움말이 «한도를 넘습니다» 안내를 따른다고 했는데 그런 문장은 화면에 없었음 (2026-11-12).
    문구가 «»로 부른 말이 «» 밖의 글자(실제 단추·칸·안내)로도 있는지 봄."""
    kinds = (".py", ".md", ".yaml", ".bat", ".txt", ".html", ".js", ".css")
    src = "".join(
        _read(p) for d in ("oreum", "app", "packaging") for p in (ROOT / d).rglob("*") if p.suffix in kinds
    )
    bare = re.sub(r"«[^»]*»", "", src)  # 다른 문구가 «»로 부른 것은 근거가 아님
    text = _read(ROOT / "oreum" / "report" / "messages.py")
    code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    names = set(re.findall(r"«([^»{}]+)»", code))
    assert len(names) >= 20, len(names)  # 뽑는 식이 깨져 빈 목록으로 통과하지 않게
    assert names >= MESSAGE_QUOTES_NOT_NAMES, MESSAGE_QUOTES_NOT_NAMES - names  # 안 쓰는 예외는 지움
    missing = sorted(n for n in names - MESSAGE_QUOTES_NOT_NAMES if n.strip("… ") not in bare)
    assert not missing, missing


def test_화면에만_쓰는_문구는_해요체로_쓴다():
    """화면 문구를 해요체로 통일함 (2026-11-15). 한 곳씩 다시 합니다체가 섞이지 않게 종류째 막음.
    분석·보고서 모듈(oreum/)도 쓰는 문구는 보고서나 AI에게 가는 글이라 합니다체 그대로 둡니다."""
    import ast

    path = ROOT / "oreum" / "report" / "messages.py"
    shared = set()
    for p in (ROOT / "oreum").rglob("*.py"):
        if p != path:
            shared |= set(re.findall(r"msg\.([A-Z][A-Z_0-9]*)", _read(p)))
    assert len(shared) >= 30, len(shared)  # 뽑는 식이 깨져 모두 예외가 되지 않게
    bad = []
    for node in ast.parse(_read(path)).body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        name = getattr(target, "id", "")
        if name in shared:
            continue
        for n in ast.walk(node.value):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                bad += [(name, w) for w in re.findall(r"[가-힣]*니다", re.sub(r"«[^»]*»", "", n.value))]
    assert bad == []


# «견주다» 꼴이지만 이용자에게 보이지 않는 글. 전에는 AI에게만 보내는 빈칸 뜻풀이 셋이 예외였는데,
# AI가 그 말을 받아 보고서 문장에 «견준»을 써서 그것도 «비교한»으로 바꿈 (2026-11-17). 이제 예외 없음
COMPARE_WORD_AI_ONLY: set[str] = set()


def test_이용자에게_보이는_글에_견주다_꼴이_없다():
    """«견주다, 견주어 보니»는 잘 안 쓰는 말이라 어색하다고 해 «비교하다»로 바꿈 (2026-11-16 사용자).
    코드의 글자(주석·docstring은 빼고)와 이용자용 문서·패키지의 글을 봄. AI 프롬프트(oreum/llm/prompts)와
    홀드아웃·골든 사례는 보지 않음."""
    import ast

    word = re.compile(r"견[주준줌줘줄]")
    found = []
    for p in APP_CODE:
        tree = ast.parse(_read(p))
        docs = {
            id(n.body[0].value)
            for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body
            and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant)
        }
        found += [
            (p.relative_to(ROOT).as_posix(), n.value)
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
            if word.search(n.value)
        ]
    assert {text for _, text in found} >= COMPARE_WORD_AI_ONLY, found  # 안 쓰는 예외는 지움
    bad = [(name, text) for name, text in found if text not in COMPARE_WORD_AI_ONLY]
    kinds = (".md", ".bat", ".txt", ".html", ".js", ".css")
    papers = [ROOT / "사용설명서.md", ROOT / "README.md", ROOT / "docs" / "패키지_점검표.md"]
    papers += [p for p in (ROOT / "packaging").rglob("*") if p.suffix in kinds]
    assert len(papers) >= 5, papers  # 찾는 식이 깨져 빈 목록으로 통과하지 않게
    for p in papers:
        name = p.relative_to(ROOT).as_posix()
        bad += [(f"{name}:{i}", x.strip()) for i, x in enumerate(_read(p).splitlines(), 1) if word.search(x)]
    assert not bad, bad


def test_설정_칸을_부르는_안내는_칸_이름_상수를_쓴다():
    """«허브 하루 호출 한도»로 불렀는데 칸 이름은 «허브 하루 호출 한도 (유동인구)»였음 (2026-11-12)."""
    from oreum.report import messages as msg

    assert f"«{msg.SETTING_HUB_QUOTA}»" in msg.HUB_OVER_DAILY
