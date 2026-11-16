"""설명 단계 — 판정 결과를 LLM이 문장으로 씁니다 (프롬프트 설계 4장, 도구(API) 설계 4장).

- 보내는 것: 가린 질문 + gate(llm)를 통과한 결과 JSON(스칼라만) + 쓸 수 있는 빈칸 목록.
  계열·원본 값은 보내지 않습니다.
- 받는 것: 구조화 출력 {answer, detail}. 한계(limitations)는 코드 문장을 그대로 씁니다.
- 빈칸 채우기 (explain.v2, 2026-11-06): 사실(판정 단계·숫자·방향·비교 지역)은 AI가 직접 쓰지 않고
  {verdict}·{effect}·{direction} 같은 빈칸으로 쓰며, 코드가 결과값으로 채웁니다. AI가 빈칸 밖에 숫자
  (질문의 날짜 제외)·판정 단계 이름·방향 표현·결과와 질문에 없는 읍면동 이름·(근거 강함이 아닐 때)
  원인 단정 표현을 쓰면 문장을 버립니다. 그래서 틀린 사실이 문장에 들어갈 자리가 없습니다.
  어긋나면 무엇이 문제였는지 한 줄을 붙여 1회 다시 요청하고, 또 어긋나거나 API를 쓸 수 없으면 템플릿 문장.
채운 빈칸의 숫자는 종류(pct·rank·z …)를 붙여 보고서의 반출 점검에 넘깁니다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from oreum.gate import gate_llm, strip_for_llm
from oreum.llm import load_prompt, provider_of
from oreum.llm.providers import Provider, Structured, failure_code, structured
from oreum.plan.notes import stale_words
from oreum.rules import Rules
from oreum.schema.artifacts import Number
from oreum.schema.run import LlmCall

EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "detail": {"type": "string"}},
    "required": ["answer", "detail"],
    "additionalProperties": False,
}
# 결과와 함께 보내는 한 줄 (프롬프트 파일이 아니라 요청 글). 질문과 실제 분석 대상이 다를 수 있음
TARGET_NOTE = (
    "\n\n실제로 분석한 대상: {target}\n"
    "지역·기간·지표는 질문이 아니라 이 줄을 따릅니다. 질문에만 있고 이 줄에 없는 행사·지역 이름으로 "
    "결과를 말하지 않습니다."
)
EXPLAIN_MAX_TOKENS = 2000  # 프롬프트 설계 7장 (2026-11-04 1000→2000: 다시 쓰기가 한도에 걸려 잘림)
EXPLAIN_EFFORT = "low"
CAUSAL = re.compile(r"덕분|효과로|때문에\s*(늘|줄|증가|감소)|영향으로|기여")
NUMBER = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")
SLOT = re.compile(r"\{([A-Za-z_]+)\}")
VERDICT_KO = {"strong": "근거 강함", "weak": "근거 약함", "none": "근거 없음", "undecidable": "판단 불가"}
VERDICT_WORDS = re.compile(r"근거\s*(강함|약함|없음)|판단\s*불가")
DIRECTION_WORDS = re.compile(r"늘었|늘어|줄었|줄어|많았|적었|증가|감소|높았|낮았|상승|하락")
MARKUP = re.compile(r"https?://|www\.|!\[|\]\(|<\s*/?\s*[A-Za-z]|`|^\s*#", re.MULTILINE)
SLOT_MEANING = {
    "verdict": "판정 단계 이름",
    "effect": "사건 기간에 비교 지역과 달랐던 정도 (부호 없는 %)",
    "direction": "effect의 방향 (많았/적었)",
    "effect_no_rain": "비 온 날을 뺀 effect",
    "direction_no_rain": "effect_no_rain의 방향 (많았/적었)",
    "chance": "실제 사건만큼 튀는 경우 (N번 중 k번꼴)",
    "n_placebo": "견준 가짜 사건 수",
    "n_comparison": "비교 지역 수",
    "comparison": "비교 지역 이름들",
    "n_small_sample": "표본이 작아 뺀 지역 수",
    "growth": "전년 같은 기간보다 달라진 정도 (부호 없는 %)",
    "growth_direction": "growth의 방향 (늘었/줄었)",
    "rank": "조회 기간 합계 순위 (N곳 가운데 k위)",
    "anomaly_z": "예년과 견준 두드러짐 (z)",
    "anomaly_direction": "anomaly_z의 방향 (높았/낮았)",
    "years": "견준 예년 수",
}
# 지역이 여럿인 현황: 지역마다 빈칸 한 벌 (첫째 지역 _a, 둘째 _b …).
# 빈칸 이름에는 숫자를 쓸 수 없어 글자로 (SLOT).
# 이때 {growth}·{growth_direction}은 지역을 모두 더한 값이라, 그 뜻을 바꿔 알림 (SLOT_MEANING_SUM)
REGION_SUFFIXES = "abcd"  # 계획의 지역 수 상한 (MAX_TARGETS = 4)
for _i, _s in enumerate(REGION_SUFFIXES, 1):
    SLOT_MEANING |= {
        f"region_{_s}": f"{_i}번째 지역 이름",
        f"growth_{_s}": f"{_i}번째 지역이 전년 같은 기간보다 달라진 정도 (부호 없는 %)",
        f"growth_direction_{_s}": f"growth_{_s}의 방향 (늘었/줄었)",
        f"rank_{_s}": f"{_i}번째 지역의 조회 기간 합계 순위 (N곳 가운데 k위)",
    }
SLOT_MEANING_SUM = {
    "growth": "지역을 모두 더한 값이 전년 같은 기간보다 달라진 정도 (부호 없는 %)",
    "growth_direction": "growth(지역을 모두 더한 값)의 방향 (늘었/줄었)",
}
KIND_OF_KEY = {
    "effect_pct": "pct", "effect_pct_no_rain": "pct", "total_growth_pct": "growth", "p": "p", "z": "z",
    "island_z": "z", "max_abs": "z", "rank": "rank", "value": "rank", "of": "scalar", "n_placebo": "scalar",
}  # fmt: skip


@dataclass
class Explanation:
    answer: str
    detail: str
    limitations: list[str]
    numbers: list[Number]
    source: str  # llm | template
    reason: str | None = None  # 템플릿으로 간 이유
    llm_calls: list[LlmCall] = field(default_factory=list)

    @property
    def texts(self) -> list[str]:
        return [t for t in (self.answer, self.detail) if t]


def _scalars(obj: Any, key: str = "") -> list[tuple[str, float]]:
    """JSON 안의 모든 숫자 (키 이름, 값). 목록은 개수도 숫자로 칩니다 (예: 비교 지역 5곳)."""
    if isinstance(obj, bool):
        return []
    if isinstance(obj, int | float):
        return [(key, float(obj))]
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in _scalars(v, k)]
    if isinstance(obj, list):
        return [(f"{key}_count", float(len(obj))), *(x for v in obj for x in _scalars(v, key))]
    return []


def _matches(x: float, v: float) -> bool:
    """문장 속 숫자 x가 결과 값 v를 반올림·부호 생략·%로 옮긴 것인지."""
    for cand in (v, abs(v), v * 100, abs(v) * 100):
        for nd in (0, 1, 2, 3, 4):
            if abs(round(cand, nd) - x) < 10 ** (-nd) / 2 + 1e-9:
                return True
    return False


def check_numbers(text: str, payload: dict, question: str) -> tuple[list[Number], list[str]]:
    """문장 속 숫자 → (종류를 붙인 숫자, 결과에 없는 숫자). 질문에 있던 숫자(날짜 등)는 허용."""
    allowed = _scalars(payload)
    # 질문 속 숫자는 날짜를 쪼갠 조각(2024, 11, 28)까지 허용합니다 («2024.11.28»은 소수처럼 읽히므로)
    asked = {float(n) for n in re.findall(r"\d+", question)} | {
        float(n.replace(",", "")) for n in NUMBER.findall(question)
    }
    found, bad = [], []
    for raw in NUMBER.findall(text):
        x = float(raw.replace(",", ""))
        hit = next((k for k, v in allowed if _matches(abs(x), v)), None)
        if hit is not None:
            found.append(Number(value=x, kind=KIND_OF_KEY.get(hit, "scalar")))
        elif x in asked or abs(x) in asked:
            continue
        else:
            bad.append(raw)
    return found, bad


def chance_k(effect: dict) -> int | None:
    """«N+1번 중 k번꼴»의 k (oreum.report.render.chance_k와 같은 계산, 결과 JSON에서)."""
    if effect.get("p") is not None:
        return max(1, round(effect["p"] * (effect["n_placebo"] + 1)))
    summary = effect.get("placebo_z_summary") or {}
    return summary.get("rank")


def slots(payload: dict) -> dict[str, tuple[str, list[Number]]]:
    """이번 결과로 쓸 수 있는 빈칸 → (채울 글자, 그 안의 숫자). 값이 없는 빈칸은 만들지 않습니다."""
    out: dict[str, tuple[str, list[Number]]] = {}
    e = payload.get("effect")
    if isinstance(e, dict):
        out["verdict"] = (VERDICT_KO[e["verdict"]], [])
        if e.get("effect_pct") is not None:
            v = e["effect_pct"]
            out["effect"] = (f"{abs(v):.1f}%", [Number(value=round(abs(v), 1), kind="pct")])
            out["direction"] = ("많았" if v >= 0 else "적었", [])
        no_rain = (e.get("rain") or {}).get("effect_pct_no_rain")
        if no_rain is not None:
            out["effect_no_rain"] = (
                f"{abs(no_rain):.1f}%",
                [Number(value=round(abs(no_rain), 1), kind="pct")],
            )
            out["direction_no_rain"] = ("많았" if no_rain >= 0 else "적었", [])
        n = e.get("n_placebo") or 0
        k = chance_k(e)
        if k is not None and n:
            nums = [Number(value=k, kind="rank"), Number(value=n + 1, kind="scalar")]
            out["chance"] = (f"{n + 1}번 중 {k}번꼴", nums)
        if n:
            out["n_placebo"] = (f"{n}개", [Number(value=n, kind="scalar")])
        comp = e.get("comparison") or []
        if comp:
            out["n_comparison"] = (f"{len(comp)}곳", [Number(value=len(comp), kind="scalar")])
            out["comparison"] = (", ".join(c["emd_nm"] for c in comp), [])
        small = (e.get("excluded") or {}).get("small_sample") or []
        if small:
            out["n_small_sample"] = (f"{len(small)}곳", [Number(value=len(small), kind="scalar")])
    s = payload.get("status")
    if isinstance(s, dict):
        if s.get("total_growth_pct") is not None:
            g = s["total_growth_pct"]
            out["growth"] = (f"{abs(g):.1f}%", [Number(value=round(abs(g), 1), kind="growth")])
            out["growth_direction"] = ("늘었" if g >= 0 else "줄었", [])
        if s.get("rank"):
            r = s["rank"]
            nums = [Number(value=r["value"], kind="rank"), Number(value=r["of"], kind="scalar")]
            out["rank"] = (f"{r['of']}곳 가운데 {r['value']}위", nums)
        for suffix, region in zip(REGION_SUFFIXES, s.get("by_region") or [], strict=False):
            out[f"region_{suffix}"] = (region["emd_nm"], [])
            if region.get("total_growth_pct") is not None:
                g = region["total_growth_pct"]
                out[f"growth_{suffix}"] = (f"{abs(g):.1f}%", [Number(value=round(abs(g), 1), kind="growth")])
                out[f"growth_direction_{suffix}"] = ("늘었" if g >= 0 else "줄었", [])
            if region.get("rank"):
                r = region["rank"]
                nums = [Number(value=r["value"], kind="rank"), Number(value=r["of"], kind="scalar")]
                out[f"rank_{suffix}"] = (f"{r['of']}곳 가운데 {r['value']}위", nums)
    a = payload.get("anomaly")
    if isinstance(a, dict):
        z = a["island_z"]
        out["anomaly_z"] = (f"{abs(z):.1f}", [Number(value=round(abs(z), 1), kind="z")])
        out["anomaly_direction"] = ("높았" if z >= 0 else "낮았", [])
        out["years"] = (f"{len(a['years'])}년", [Number(value=len(a["years"]), kind="scalar")])
    return out


def _emd_names() -> list[str]:
    from oreum.data import refs

    return sorted(refs.emd()["emd_nm"], key=len, reverse=True)  # «이도2동»을 «이도»보다 먼저


# ---------------------------------------------------------------- 검사의 헛걸림 줄이기 (2026-11-16)
# 실제 AI 20건 중 7건이 사실을 지어내지 않았는데도 걸려 틀 문장이 됐음. 아래 셋만 풀고 나머지는 그대로 막음.
# (a) 지수 기준값: 현황 결과의 base가 «조회 기간 평균 = 100»일 때, 지수·평균·기준을 말하는 문장 속의 그 숫자
_SENTENCE = re.compile(r"[^.!?\n]+")
_INDEX_CONTEXT = re.compile(r"지수|평균|기준")
# (b) 달 이름: 질문이 영어 달 이름으로 말한 달을 «1월»로 옮겨 쓴 것 (한글 «1월»은 질문 속 숫자라 전부터 허용)
_EN_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_EN_MONTH = re.compile(
    r"(?<![a-z])(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![a-z])"
)
# (c) 방향 말: 결과를 단정하지 않는 두 문맥만. 좁게 잡습니다 (모호하면 막는 쪽).
_DIR_PAST = r"(?:늘었|줄었|많았|적었|높았|낮았)"
_DIR_NOUN = r"(?:증가|감소|상승|하락)"
# 부정: «늘었다고 보기 어렵», «늘어난 것으로 확인되지 않», «증가했다고 단정하기는 어렵»
_NEGATED = re.compile(
    rf"(?:{_DIR_PAST}다고|{_DIR_NOUN}했다고|(?:늘어난|줄어든|{_DIR_NOUN}한)\s*것으로)\s*"
    r"(?:보기(?:는|에는)?\s*어렵|볼\s*수(?:는)?\s*없|확인되지\s*않|확인할\s*수(?:는)?\s*없|"
    r"단정(?:하기(?:는)?\s*어렵|할\s*수(?:는)?\s*없)|말하기(?:는)?\s*어렵|말할\s*수(?:는)?\s*없)"
)
# 질문 되받기: «늘었나», «늘었는지», «증가했는지» (질문에 같은 방향 말이 있을 때만)
_ECHO = re.compile(rf"({_DIR_PAST}|{_DIR_NOUN})(?:했)?(?:나(?:요)?(?![가-힣])|는지|을까|는가)")


def _asked_months(question: str) -> set[int]:
    """질문이 영어 달 이름으로 말한 달 (Jan, January → 1)."""
    return {_EN_MONTHS.index(m[:3]) + 1 for m in _EN_MONTH.findall(question.lower())}


def _drop_index_base(text: str, payload: dict) -> str:
    """지수 기준값을 말하는 문장에서 그 숫자를 지웁니다. 지수를 쓰지 않는 결과이면 그대로."""
    status = payload.get("status")
    base = status.get("base", "") if isinstance(status, dict) else ""
    for n in re.findall(r"=\s*(\d+)", base):
        number = re.compile(rf"(?<![\d.,]){n}(?![\d.,]*\d)(?!\s*[명개건곳원%배위])")

        def strip(m: re.Match, number: re.Pattern = number) -> str:
            return number.sub(" ", m.group(0)) if _INDEX_CONTEXT.search(m.group(0)) else m.group(0)

        text = _SENTENCE.sub(strip, text)
    return text


def _drop_soft_directions(text: str, payload: dict, question: str) -> str:
    """결과를 단정하지 않는 방향 말(부정·질문 되받기)을 지웁니다. 남은 방향 말은 전처럼 막힙니다.

    부정 문맥은 효과 판정이 «근거 강함»이 아닐 때만 봐줍니다: 근거 강함인데 «늘었다고 보기 어렵다»는
    결과와 어긋나고, 현황·이례성에는 부정할 판정이 없습니다.
    """
    e = payload.get("effect")
    if isinstance(e, dict) and e.get("verdict") in ("weak", "none", "undecidable"):
        text = _NEGATED.sub(" ", text)
    return _ECHO.sub(lambda m: " " if m.group(1) in question else m.group(0), text)


def raw_problems(raw: str, payload: dict, question: str, allowed: dict) -> list[str]:
    """빈칸을 채우기 전 AI 문장에서 «직접 쓴 사실»을 찾습니다. 비어 있으면 통과."""
    problems = []
    unknown = sorted(set(SLOT.findall(raw)) - set(allowed))
    if unknown:
        problems.append(f"쓸 수 없는 빈칸 {', '.join('{' + u + '}' for u in unknown)}")
    bare = SLOT.sub(" ", raw)
    if MARKUP.search(bare):
        problems.append("링크·이미지·HTML·마크다운 문법")
    months = " ".join(f"{m}월" for m in sorted(_asked_months(question)))
    target = payload.get("target") or ""  # 실제로 분석한 대상 줄의 날짜도 써도 되는 숫자
    _, bad = check_numbers(_drop_index_base(bare, payload), {}, f"{question} {months} {target}")
    if bad:
        problems.append(f"빈칸 밖의 숫자 {', '.join(bad)}")
    if VERDICT_WORDS.search(bare):
        problems.append("판정 단계 이름을 직접 씀 ({verdict}로)")
    if m := DIRECTION_WORDS.search(_drop_soft_directions(bare, payload, question)):
        problems.append(f"방향 표현 «{m.group(0)}»을 직접 씀 (방향 빈칸으로)")
    known = question + json.dumps(payload, ensure_ascii=False)
    stray = []
    for name in _emd_names():
        if name in bare and name not in known:
            stray.append(name)
            bare = bare.replace(name, " ")
    if stray:
        problems.append(f"결과와 질문에 없는 지역 {', '.join(stray)}")
    # 되묻기에서 바뀐 계획: 처음 질문에만 있던 행사·지역 이름으로 결과를 말하면 틀린 설명 (2026-11-16)
    stale = [w for w in stale_words(question) if w in bare and w not in target]
    if stale:
        names = ", ".join(stale)
        problems.append(f"실제로 분석한 대상이 아닌 이름 {names} (처음 질문에만 있음. 대상: {target})")
    e = payload.get("effect")
    strong = isinstance(e, dict) and e.get("verdict") == "strong" and "anomaly" not in payload
    if not strong and CAUSAL.search(bare):
        problems.append("원인을 단정하는 표현(덕분에·효과로·때문에)")
    return problems


def fill(raw: str, allowed: dict[str, tuple[str, list[Number]]]) -> tuple[str, list[Number]]:
    """빈칸을 결과값으로 채웁니다. (채운 문장, 쓴 빈칸의 숫자)."""
    nums: list[Number] = []
    for name in SLOT.findall(raw):
        nums += allowed[name][1]
    return SLOT.sub(lambda m: allowed[m.group(1)][0], raw), nums


def build_payload(
    question: str, effect=None, status=None, anomaly=None, regions=(), target: str | None = None
) -> dict:
    """설명 단계에 보낼 값 (화이트리스트로 떼어냄). 결과 객체의 계열은 여기서 빠집니다.

    regions: 지역이 여럿인 현황의 지역별 결과. status.by_region에 지역 이름·전년 대비·순위만 담습니다
    (계열은 담지 않음). 없으면 보내는 값은 예전과 같습니다.
    target: 실제로 분석한 대상 한 줄 (지역·데이터·기간, oreum.pipeline.target_line). 되묻기에서 주제가
    바뀌면 질문과 대상이 달라서, 설명이 대상 이름을 질문이 아니라 이 줄에서 가져오게 함께 보냅니다.
    """
    raw = {"question": question}
    if target:
        raw["target"] = target
    for name, obj in (("effect", effect), ("status", status), ("anomaly", anomaly)):
        if obj is not None:
            raw[name] = obj.model_dump(mode="json")
    if regions and status is not None:
        raw["status"]["by_region"] = [
            {
                "emd_nm": r.emd_nm,
                "total_growth_pct": r.status.total_growth_pct,
                "rank": r.status.rank.model_dump(mode="json") if r.status.rank else None,
            }
            for r in regions
        ]
    return strip_for_llm(raw)


def _slot_list(allowed: dict[str, tuple[str, list[Number]]]) -> str:
    meaning = {**SLOT_MEANING, **SLOT_MEANING_SUM} if "region_a" in allowed else SLOT_MEANING
    return "\n".join(f"- {{{k}}}: {meaning[k]} → «{v}»" for k, (v, _) in allowed.items())


def _ask(
    client: Any, rules: Rules, payload: dict, allowed: dict, feedback: str | None, provider: Provider
) -> Structured:
    user = (
        "결과 JSON:\n" + json.dumps(payload, ensure_ascii=False, sort_keys=True)
        + "\n\n쓸 수 있는 빈칸 (→ 뒤는 코드가 채울 값):\n" + _slot_list(allowed)
    )  # fmt: skip
    if payload.get("target"):
        user += TARGET_NOTE.format(target=payload["target"])
    if feedback:
        user += f"\n\n앞 답변의 문제: {feedback} 사실은 위 빈칸으로만 써서 다시 써 주세요."
    return structured(
        provider, client, rules.llm.model, EXPLAIN_EFFORT, EXPLAIN_MAX_TOKENS,
        load_prompt(rules.llm.explain_prompt), user, EXPLAIN_SCHEMA, "explanation",
    )  # fmt: skip


def explain(
    client: Any,
    rules: Rules,
    payload: dict,
    template: Explanation,
    provider: Provider | None = None,
) -> Explanation:
    """LLM 설명. client가 없거나 실패하면 template를 그대로(이유를 달아) 돌려줍니다."""
    if client is None:
        return _fallback(template, "LLM_UNAVAILABLE", [])
    if not gate_llm(payload).passed:
        return _fallback(template, "LLM_WHITELIST", [])
    question = payload.get("question", "")
    provider = provider or provider_of(rules.llm.model)
    allowed = slots(payload)
    calls: list[LlmCall] = []
    feedback = None
    for _ in range(2):  # 처음 + 다시 쓰기 1회
        try:
            got = _ask(client, rules, payload, allowed, feedback, provider)
        except Exception as e:  # 연결·한도·인증 등 → 템플릿 (판정에는 영향 없음). 까닭은 남김
            return _fallback(template, failure_code(e, f"설명 쓰기, 모델 {rules.llm.model}"), calls)
        calls.append(
            LlmCall(
                stage="explain", model=rules.llm.model, prompt_version=rules.llm.explain_prompt,
                input_tokens=got.input_tokens, output_tokens=got.output_tokens,
            )
        )  # fmt: skip
        if got.stop in ("refusal", "max_tokens"):
            return _fallback(template, "LLM_REFUSAL", calls)
        out = got.data
        if out is None:
            feedback = "JSON 형식이 아닙니다."
            continue
        problems = raw_problems(f"{out['answer']}\n{out['detail']}", payload, question, allowed)
        if not problems:
            answer, n1 = fill(out["answer"], allowed)
            detail, n2 = fill(out["detail"], allowed)
            numbers = list({(n.value, n.kind): n for n in n1 + n2}.values())
            return Explanation(answer, detail, list(template.limitations), numbers, "llm", None, calls)
        feedback = " / ".join(problems) + "."
    return _fallback(template, "LLM_CHECK_FAILED", calls)


def _fallback(template: Explanation, reason: str, calls: list[LlmCall]) -> Explanation:
    return Explanation(
        template.answer, template.detail, template.limitations, template.numbers, "template", reason, calls
    )
