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
    "n_placebo": "비교한 가짜 사건 수",
    "n_comparison": "비교 지역 수",
    "comparison": "비교 지역 이름들",
    "n_small_sample": "표본이 작아 뺀 지역 수",
    "growth": "전년 같은 기간보다 달라진 정도 (부호 없는 %)",
    "growth_direction": "growth의 방향 (늘었/줄었)",
    "rank": "조회 기간 합계 순위 (N곳 가운데 k위)",
    "anomaly_z": "예년과 비교한 두드러짐 (z)",
    "anomaly_direction": "anomaly_z의 방향 (높았/낮았)",
    "years": "비교한 예년 수",
    # 현황에서 더 읽어 낸 값 (2026-11-17): 달 이름·지역 이름·값을 따로 주지 않고 «사실 한 덩어리»로 줍니다.
    # 처음에는 {peak_month}·{top_region}·{total}을 따로 주고 «{peak_month}이 가장 많았» 꼴만
    # 방향 말을 허용했는데,
    # 부정문(«…가장 많았다고 보기 어렵»)과 뒤바뀐 짝(«가장 많은 달은 {low_month}»)이 검사를 통과했음 (검토).
    # 덩어리는 «…많았»·«…적었»·«…이었»처럼 끝이 열려 있어 방향 빈칸처럼 뒤에 «습니다»·«고»를 붙여 씁니다.
    # 합계·평균이 든 size_fact는 공개 데이터일 때만 목록에 나옵니다
    "peak_fact": "가장 많은 달과 가장 적은 달 (끝이 열린 문장 덩어리)",
    "weekend_fact": "주말과 평일 비교 (끝이 열린 문장 덩어리)",
    "size_fact": "조회 기간 합계와 평균 (끝이 열린 문장 덩어리)",
    # 지역이 여럿인 현황: 조회 기간 합계 순위로 가린 지역 사이의 크기 비교.
    # AI가 «애월읍이 한림읍보다 많았습니다»를 지역 이름으로 직접 써서 문장이 버려졌음 (2026-11-17 실제 AI)
    "top_fact": "조회 기간 합계로 본 지역 사이의 크기 비교 (끝이 열린 문장 덩어리)",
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
        f"peak_fact_{_s}": f"{_i}번째 지역의 가장 많은 달과 적은 달 (지역 이름으로 시작하는 덩어리)",
        f"size_fact_{_s}": f"{_i}번째 지역의 조회 기간 합계와 평균 (지역 이름으로 시작하는 덩어리)",
    }
# 보고서 초점 (계획의 focus) → AI에게 알리는 말
FOCUS_NOTE = {
    "when": "when (시기: 가장 많은 달과 적은 달, 주말과 평일)",
    "where": "where (지역 비교: 어느 지역이 더 큰지와 지역마다의 값)",
    "size": "size (규모: 합계와 평균)",
    "trend": "trend (추세: 전년 같은 기간과 비교한 변화와 순위)",
}
# 초점의 답이 든 빈칸과, answer를 쓰는 본보기
FOCUS_SLOT = {"when": "peak_fact", "where": "top_fact", "size": "size_fact"}
FOCUS_EXAMPLE = {
    "when": "방문객은 {peak_fact}습니다.",
    "where": "조회 기간 합계로 보면 {top_fact}습니다.",
    "size": "{size_fact}습니다.",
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
    # AI가 문장에 쓴 빈칸 이름. 보고서가 같은 값의 규칙 문장을 다시 붙이지 않게 (render.rest_facts)
    slots_used: frozenset[str] = frozenset()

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
    from oreum.report.messages import way  # 문구 모듈은 여기서만 씀 (서로 불러오지 않게 함수 안에서)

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
            out["growth_direction"] = (way(g), [])  # 0.0%면 «차이로 거의 같았» (규칙 문장과 같은 말)
        if s.get("rank"):
            r = s["rank"]
            nums = [Number(value=r["value"], kind="rank"), Number(value=r["of"], kind="scalar")]
            out["rank"] = (f"{r['of']}곳 가운데 {r['value']}위", nums)
        for suffix, region in zip(REGION_SUFFIXES, s.get("by_region") or [], strict=False):
            out[f"region_{suffix}"] = (region["emd_nm"], [])
            if region.get("total_growth_pct") is not None:
                g = region["total_growth_pct"]
                out[f"growth_{suffix}"] = (f"{abs(g):.1f}%", [Number(value=round(abs(g), 1), kind="growth")])
                out[f"growth_direction_{suffix}"] = (way(g), [])
            if region.get("rank"):
                r = region["rank"]
                nums = [Number(value=r["value"], kind="rank"), Number(value=r["of"], kind="scalar")]
                out[f"rank_{suffix}"] = (f"{r['of']}곳 가운데 {r['value']}위", nums)
        regions = s.get("by_region") or []
        if not regions:
            out |= _fact_slots(s.get("facts"))
        # 지역이 여럿이면 더한 값의 달·합계는 빈칸으로 주지 않음 (어느 지역의 것인지 헷갈려 틀린 말이 됨)
        for suffix, region in zip(REGION_SUFFIXES, regions, strict=False):
            each = _fact_slots(region.get("facts"), region["emd_nm"])
            out |= {f"{k}_{suffix}": v for k, v in each.items()}
        ranked = sorted((r["rank"]["value"], r["emd_nm"]) for r in regions if r.get("rank"))
        if len(ranked) > 1 and len(ranked) == len(regions) and len({v for v, _ in ranked}) == len(ranked):
            top, bottom = ranked[0][1], ranked[-1][1]  # 순위 숫자가 작을수록 합계가 큼
            if len(ranked) == 2:
                out["top_fact"] = (f"{top}이 {bottom}보다 많았", [])
            else:
                out["top_fact"] = (f"{top}이 가장 많았고 {bottom}이 가장 적었", [])
    a = payload.get("anomaly")
    if isinstance(a, dict):
        z = a["island_z"]
        out["anomaly_z"] = (f"{abs(z):.1f}", [Number(value=round(abs(z), 1), kind="z")])
        out["anomaly_direction"] = ("높았" if z >= 0 else "낮았", [])
        out["years"] = (f"{len(a['years'])}년", [Number(value=len(a["years"]), kind="scalar")])
    return out


def _month_ko(ym: str) -> str:
    """«2026-08» → «2026년 8월»."""
    y, m = ym.split("-")
    return f"{int(y)}년 {int(m)}월"


def _fact_slots(f: Any, name: str | None = None) -> dict[str, tuple[str, list[Number]]]:
    """현황에서 더 읽어 낸 값의 빈칸 (payload의 status.facts). 값이 없는 것은 만들지 않습니다.

    name을 주면 그 지역의 덩어리 («애월읍은 …», «애월읍의 …». 읍·면·동은 모두 받침으로 끝남)이고,
    주말·평일 덩어리는 지역이 하나일 때만 만듭니다. 합계·평균은 수준 값이라 kind="level":
    보고서의 반출 점검이 센터 데이터에서 막습니다 (센터 데이터는 보낼 때 이미 빠져 있음).
    """
    from oreum.analysis.facts import fmt_level

    out: dict[str, tuple[str, list[Number]]] = {}
    if not isinstance(f, dict):
        return out
    if f.get("peak_month") and f.get("low_month"):
        head = f"{name}은 " if name else ""
        peak, low = _month_ko(f["peak_month"]), _month_ko(f["low_month"])
        out["peak_fact"] = (f"{head}{peak}이 가장 많았고 {low}이 가장 적었", [])
    if name is None:
        ratio = f.get("weekend_ratio")
        if ratio is not None:
            text = f"주말 하루 평균이 평일 하루 평균의 {ratio:.2f}배였"
            out["weekend_fact"] = (text, [Number(value=ratio, kind="scalar")])
        elif f.get("weekend") in ("more", "less"):
            out["weekend_fact"] = (f"주말이 평일보다 {'많았' if f['weekend'] == 'more' else '적었'}", [])
        elif f.get("weekend") == "same":
            out["weekend_fact"] = ("주말과 평일이 비슷했", [])
    if f.get("mean") is not None:
        # 유동인구는 단위가 빈 글자: 숫자 바로 뒤에 «이었»이 붙지 않게 «수준»을 둠 (사람 수가 아닌 값)
        unit = f.get("unit") or " 수준"
        label = "하루 평균" if f.get("period") == "D" else "한 달 평균"
        mean = f"{fmt_level(f['mean'])}{unit}"
        nums = [Number(value=f["mean"], kind="level")]
        if f.get("total") is not None:
            whose = f"{name}의 " if name else ""
            text = f"{whose}조회 기간 합계는 {fmt_level(f['total'])}{unit}, {label}은 {mean}이었"
            nums = [Number(value=f["total"], kind="level"), *nums]
        else:  # 더하면 뜻이 없는 지표 (거주·근무인구 등): 평균만
            text = f"{name}의 {label}은 {mean}이었" if name else f"조회 기간의 {label}은 {mean}이었"
        out["size_fact"] = (text, nums)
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


# 끝이 열린 빈칸(방향 «늘었»·«많았», 사실 덩어리 «…가장 적었»·«…이었») 바로 뒤에 붙일 수 있는 말.
# 실제 AI 글에 «낮았은 편», «늘었는 방향»이 나왔고, «…았다고 보기 어렵»(부정)·«…았을 것으로»(추측)는
# 결과와 다른 말이 됨 (2026-11-17 검토). 그래서 문장을 맺거나 잇는 말만 받습니다
_OPEN_SLOT_BAD = re.compile(
    r"\{(\w*(?:direction|fact)\w*)\}(?!습니다|고(?![가-힣])|으며|지만|으나|는데|으므로)"
)


# «{anomaly_direction}고 나타났습니다» → «낮았고 나타났습니다» (2026-11-18 실제 AI). «고»는 다음 말을 잇는
# 자리라 받지만, 바로 뒤에 «나타났다·보였다·확인됐다»가 오면 한 문장을 잘못 맺은 것
_OPEN_SLOT_THEN_SEEN = re.compile(
    r"\{(\w*(?:direction|fact)\w*)\}고\s*(?:나타났|보였|보입|확인됐|확인되|관찰됐|관찰되|집계됐|집계되)"
)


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


_REGION_SLOT = re.compile(rf"^(growth_direction|growth|rank|peak_fact|size_fact)_([{REGION_SUFFIXES}])$")
_GROWTH_SLOT = re.compile(rf"\{{growth(?:_direction)?_([{REGION_SUFFIXES}])\}}")


def _region_problems(raw: str, allowed: dict) -> list[str]:
    """지역이 여럿인 현황에서 AI가 한 지역만 골라 쓴 것을 찾습니다 (2026-11-18 실제 AI).

    네 곳을 물었는데 «{peak_fact_a}습니다. {size_fact_a}습니다.»처럼 첫 지역만 자세히 쓰고 나머지 지역의
    전년 대비는 본문에 없었고, «{growth_direction_a}고 … {growth_a} 달라졌습니다»처럼 어느 지역인지 없는
    문장이 나왔음. 숫자는 맞아 다른 검사는 모두 통과했음.
    - 지역별 빈칸 한 종류(전년 대비·순위·가장 많은 달·합계)를 쓰면 그 빈칸이 있는 모든 지역의 것을 써야 함.
      아예 안 쓰는 것은 괜찮음 (표와 규칙 문장에 있음).
    - 지역별 전년 대비 빈칸은 같은 문장에서 그 지역 이름 뒤에 써야 함.
    """
    problems = []
    families: dict[str, set[str]] = {}
    for name in allowed:
        if m := _REGION_SLOT.match(name):
            families.setdefault(m.group(1).replace("growth_direction", "growth"), set()).add(m.group(2))
    used: dict[str, set[str]] = {}
    for name in SLOT.findall(raw):
        if m := _REGION_SLOT.match(name):
            used.setdefault(m.group(1).replace("growth_direction", "growth"), set()).add(m.group(2))
    missing = [
        f"{{{family}_{s}}}"
        for family, have in families.items()
        for s in sorted(have - used.get(family, set()))
        if used.get(family)
    ]
    if missing:
        problems.append(
            f"지역별 빈칸을 일부 지역만 씀 ({', '.join(missing)} 없음): "
            "한 종류를 쓰면 모든 지역의 것을 쓰고, 길면 그 종류를 통째로 뺌"
        )
    nameless = []
    for sentence in _SENTENCE.findall(raw):
        for m in _GROWTH_SLOT.finditer(sentence):
            s = m.group(1)
            before = sentence[: m.start()]
            name = allowed.get(f"region_{s}", ("", []))[0]
            if f"{{region_{s}}}" not in before and not (name and name in before):
                nameless.append(f"{{region_{s}}}")
    if nameless:
        names = ", ".join(dict.fromkeys(nameless))
        problems.append(f"지역별 전년 대비 빈칸 앞에 어느 지역인지 없음: 같은 문장에서 {names} 뒤에 씀")
    return problems


def raw_problems(raw: str, payload: dict, question: str, allowed: dict) -> list[str]:
    """빈칸을 채우기 전 AI 문장에서 «직접 쓴 사실»을 찾습니다. 비어 있으면 통과."""
    problems = []
    unknown = sorted(set(SLOT.findall(raw)) - set(allowed))
    if unknown:
        problems.append(f"쓸 수 없는 빈칸 {', '.join('{' + u + '}' for u in unknown)}")
    if m := _OPEN_SLOT_BAD.search(raw):
        problems.append(f"빈칸 {{{m.group(1)}}} 바로 뒤에는 «습니다»·«고»·«으며»·«지만»·«는데»만 붙임")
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
    # 지역 이름을 직접 쓰고 바로 뒤에 같은 이름의 빈칸을 또 쓰면 «애월읍이 애월읍이 한림읍보다 …»가 됨
    # (2026-11-17 실제 AI 글). 채운 글에서 같은 지역 이름이 조사만 사이에 두고 이어지면 다시 쓰게 함
    filled = SLOT.sub(lambda m: allowed[m.group(1)][0] if m.group(1) in allowed else " ", raw)
    twice = [
        n for n in _emd_names() if re.search(rf"{re.escape(n)}(?:이|가|은|는)?[\s,]+{re.escape(n)}", filled)
    ]
    if twice:
        problems.append(
            f"같은 지역 이름을 이어서 두 번 씀 ({', '.join(twice)}): 이름을 직접 쓰지 말고 빈칸만"
        )
    problems += _region_problems(raw, allowed)
    if m := _OPEN_SLOT_THEN_SEEN.search(raw):
        problems.append(
            f"빈칸 {{{m.group(1)}}} 뒤에 «고 나타났습니다» 꼴을 붙임: «{{{m.group(1)}}}습니다»로 문장을 맺음"
        )
    if "anomaly" in payload:  # 제주 전체: 읍면동별 값은 화면과 보고서에 내지 않음
        text = SLOT.sub(" ", raw)  # bare는 위에서 «결과에 없는 지역»을 이미 지운 글이라 원문으로 봄
        named = [n for n in _emd_names() if n in text and n not in f"{question} {target}"]
        if named:
            problems.append(
                f"제주 전체 분석에서 읍면동 이름을 씀 ({', '.join(named)}): 읍면동별 값은 빼고 도 전체만"
            )
    e = payload.get("effect")
    strong = isinstance(e, dict) and e.get("verdict") == "strong" and "anomaly" not in payload
    if not strong and CAUSAL.search(bare):
        problems.append("원인을 단정하는 표현(덕분에·효과로·때문에)")
    return problems


# 순위 빈칸은 «41곳 가운데 10위»로 채워지는데, AI가 그 앞에 «41곳 가운데»를 한 번 더 써서 «빈칸 밖의 숫자»로
# 문장이 버려지는 일이 잦았음 (2026-11-17 실제 AI: 걸린 문장 여섯 가운데 넷). 겹친 앞말만 지웁니다.
_RANK_HEAD = re.compile(
    r"(?:읍면동\s*)?(\d+)곳\s*(?:가운데|중(?:에서)?)\s*(?:합계\s*)?(?:순위는\s*)?(?=\{(rank(?:_[a-d])?)\})"
)


# 끝이 열린 빈칸 뒤에 어미 없이 문장을 끝낸 것 («…비교하면 {weekend_fact}.»): «습니다»를 붙여 맺습니다.
# 뜻이 바뀌지 않는 손질이라 다시 쓰게 하지 않습니다 (2026-11-17 실제 AI: 여덟 번 가운데 한 번꼴)
_OPEN_SLOT_END = re.compile(r"(\{\w*(?:direction|fact)\w*\})(?=\s*\.|\s*$)", re.MULTILINE)


# 방향·사실 빈칸 뒤에 «고 나타났습니다»로 문장을 맺은 것 → «습니다». «많았고 나타났습니다»는 «많았습니다»와
# 뜻이 같고 문법만 틀린 꼴이라 바로잡아 받습니다. 다시 쓰게 해도 AI가 같은 꼴로 써서, 방어축제 효과 판정의
# 설명이 10번 중 4번 규칙 문장으로 떨어졌음 (2026-11-18 실제 AI). 문장을 맺지 않은 꼴(«…고 나타났으며»)은
# 손대지 않고 raw_problems가 다시 쓰게 합니다.
_SEEN_ENDING = re.compile(
    r"(\{\w*(?:direction|fact)\w*\})고\s*(?:나타났습니다|보였습니다|확인됐습니다|확인되었습니다|관찰됐습니다|관찰되었습니다)"
)


def tidy(raw: str, allowed: dict[str, tuple[str, list[Number]]]) -> str:
    """AI 문장의 뜻을 바꾸지 않는 손질 셋: 순위 빈칸 앞에 겹쳐 쓴 «N곳 가운데»를 지우고 (N이 그 빈칸에 든
    곳 수와 같을 때만), 끝이 열린 빈칸으로 끝난 문장에 «습니다»를 붙이고, 빈칸 뒤 «고 나타났습니다»를
    «습니다»로 바로잡습니다."""

    def drop(m: re.Match) -> str:
        nums = allowed.get(m.group(2), ("", []))[1]
        same = any(n.kind == "scalar" and int(n.value) == int(m.group(1)) for n in nums)
        return "" if same else m.group(0)

    return _OPEN_SLOT_END.sub(r"\1습니다", _SEEN_ENDING.sub(r"\1습니다", _RANK_HEAD.sub(drop, raw)))


def fill(raw: str, allowed: dict[str, tuple[str, list[Number]]]) -> tuple[str, list[Number]]:
    """빈칸을 결과값으로 채웁니다. (채운 문장, 쓴 빈칸의 숫자)."""
    nums: list[Number] = []
    for name in SLOT.findall(raw):
        nums += allowed[name][1]
    return SLOT.sub(lambda m: allowed[m.group(1)][0], raw), nums


def build_payload(
    question: str, effect=None, status=None, anomaly=None, regions=(), target: str | None = None,
    facts: dict | None = None, region_facts=(), focus: str | None = None,
) -> dict:  # fmt: skip
    """설명 단계에 보낼 값 (화이트리스트로 떼어냄). 결과 객체의 계열은 여기서 빠집니다.

    regions: 지역이 여럿인 현황의 지역별 결과. status.by_region에 지역 이름·전년 대비·순위만 담습니다
    (계열은 담지 않음). 없으면 보내는 값은 예전과 같습니다.
    target: 실제로 분석한 대상 한 줄 (지역·데이터·기간, oreum.pipeline.target_line). 되묻기에서 주제가
    바뀌면 질문과 대상이 달라서, 설명이 대상 이름을 질문이 아니라 이 줄에서 가져오게 함께 보냅니다.
    facts·region_facts: 현황에서 더 읽어 낸 값 (oreum.analysis.facts.llm_facts가 만든 dict. 센터 데이터면
    수준 값이 이미 빠져 있음). region_facts는 regions와 같은 순서. focus: 현황 보고서의 초점.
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
        for row, each in zip(raw["status"]["by_region"], region_facts, strict=False):
            if each:
                row["facts"] = each
    if facts and status is not None:
        raw["status"]["facts"] = facts
    if focus and status is not None:
        raw["focus"] = focus
    return strip_for_llm(raw)


def _slot_list(allowed: dict[str, tuple[str, list[Number]]]) -> str:
    meaning = {**SLOT_MEANING, **SLOT_MEANING_SUM} if "region_a" in allowed else SLOT_MEANING
    return "\n".join(f"- {{{k}}}: {meaning[k]} → «{v}»" for k, (v, _) in allowed.items())


REGION_PROMPT = "explain_regions.v1"  # 지역이 여럿일 때 사용자 글 끝에 붙이는 안내
NOT_PEOPLE_NOTE = (
    "\n\n합계와 평균은 사람 수가 아니라 통신 자료로 추정한 유동인구 값입니다. "
    "«몇 명»이라고 쓰거나 사람 수·방문객 수라고 풀이하지 않습니다."
)


def _unitless(payload: dict) -> bool:
    """합계·평균을 단위 없이 말하는 지표인가 (유동인구: facts의 unit이 빈 글자)."""
    status = payload.get("status") or {}
    facts = [status.get("facts"), *((r or {}).get("facts") for r in status.get("by_region") or [])]
    return any(f is not None and f.get("unit") == "" for f in facts)


def _ask(
    client: Any, rules: Rules, payload: dict, allowed: dict, feedback: str | None, provider: Provider
) -> Structured:
    user = (
        "결과 JSON:\n" + json.dumps(payload, ensure_ascii=False, sort_keys=True)
        + "\n\n쓸 수 있는 빈칸 (→ 뒤는 코드가 채울 값):\n" + _slot_list(allowed)
        + "\n→ 뒤의 값은 참고용입니다. answer와 detail 어디에도 값을 옮겨 쓰지 말고 {빈칸 이름}을 씁니다."
    )  # fmt: skip
    if payload.get("target"):
        user += TARGET_NOTE.format(target=payload["target"])
    if payload.get("focus") in FOCUS_NOTE:
        user += f"\n\n보고서 초점: {FOCUS_NOTE[payload['focus']]}."
        lead = FOCUS_SLOT.get(payload["focus"])
        if lead in allowed:  # 초점의 답이 든 빈칸을 answer에 꼭 쓰게 (값을 직접 옮겨 쓰면 문장이 버려짐)
            user += f" answer는 {{{lead}}}를 넣어 한 문장으로 씁니다. 예: «{FOCUS_EXAMPLE[payload['focus']]}»"
        else:
            user += " 이 초점의 답이 든 빈칸이 목록에 없으니, 목록에 있는 빈칸으로 답합니다."
    if "region_a" in allowed:
        # 지역별 빈칸을 쓰는 법은 지역이 여럿일 때만 보냄. 설명 프롬프트에 늘 넣었더니(explain.v4) 지역이
        # 하나인 현황에서 AI가 없는 빈칸({growth_direction_a})을 쓰고 방향 빈칸 뒤 말을 틀려, 처음 쓴 문장이
        # 통과하는 비율이 6/6에서 2/10로 떨어졌음 (2026-11-18 실제 AI, 애월읍 외식업 현황)
        user += "\n\n" + load_prompt(REGION_PROMPT).strip()
    if _unitless(payload):  # 유동인구 값을 «찾은 사람의 대략적인 규모»처럼 사람 수로 풀이했음 (2026-11-17)
        user += NOT_PEOPLE_NOTE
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
        out = {k: tidy(out[k], allowed) for k in ("answer", "detail")}
        problems = raw_problems(f"{out['answer']}\n{out['detail']}", payload, question, allowed)
        if not problems:
            answer, n1 = fill(out["answer"], allowed)
            detail, n2 = fill(out["detail"], allowed)
            numbers = list({(n.value, n.kind): n for n in n1 + n2}.values())
            used = frozenset(SLOT.findall(out["answer"] + " " + out["detail"]))
            return Explanation(answer, detail, list(template.limitations), numbers, "llm", None, calls, used)
        feedback = " / ".join(problems) + "."
    return _fallback(template, "LLM_CHECK_FAILED", calls)


def _fallback(template: Explanation, reason: str, calls: list[LlmCall]) -> Explanation:
    return Explanation(
        template.answer, template.detail, template.limitations, template.numbers, "template", reason, calls
    )
