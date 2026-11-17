"""LLM 계획 루프 — 질문 → 분석 계획 (도구(API) 설계 3장, 프롬프트 설계 2·3장).

LLM에는 도구 4개(search_spec, plan_check, ask_user, submit_plan)만 줍니다. 루프 제어는 파이썬이 합니다.
- 수정은 rules.plan.max_revisions회, 도구 호출은 max_tool_calls회, 시간은 max_seconds초까지.
  셋 다 «사용자 답 한 번 사이»마다 셉니다. 사용자가 되묻기를 읽고 답하는 시간은 넣지 않습니다
  (전에는 첫 질문부터 쌓여서 몇 번 답하면 갑자기 폼으로 넘어갔음, 2026-11-07).
  되묻기는 MAX_ASKS번까지. 넘으면 마지막 초안과 문제 목록을 들고 폼 모드로 넘어갑니다.
- submit_plan의 입력은 plan_check를 한 번 더 돌려 ok일 때만 받습니다.
- 질문 속 날짜·지역 이름 밖 숫자는 [수치]로 가려 보냅니다.
- 키가 없거나, API 오류·거절·토큰 초과면 폼 모드 (판정은 LLM과 무관하므로 결과가 같습니다).
ask_user를 부르면 루프가 멈추고 질문을 화면에 돌려줍니다. 사용자가 답하면 answer()로 이어 갑니다.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

import pandas as pd

from oreum.data import bundle, refs
from oreum.llm import load_prompt, provider_of, tool_descriptions
from oreum.llm.providers import AnthropicConversation, Provider, Step, conversation, failure_code
from oreum.plan.check import EFFECT_KINDS, data_end, plan_check
from oreum.plan.form import draft_from_form, rain_default
from oreum.plan.mask import mask_numbers
from oreum.plan.notes import changed_question, said_problems, says_time, topic_answer, topic_changed
from oreum.report import messages as msg
from oreum.rules import Rules
from oreum.schema.plan import PlanCheck, PlanDraft, Revision
from oreum.schema.run import LlmCall
from oreum.spec import get_spec, load_spec, search_spec, series

DATE_HINT = "YYYY-MM-DD"


def _choices() -> tuple[list[str], list[str], list[str]]:
    """스키마에 박을 선택지 (읍면동 43곳, 분석할 수 있는 데이터, 그 지표).

    strict 도구라 AI가 목록 밖 값을 출력할 수 없습니다 — 없는 지역·데이터 환각을 구조로 막음 (2026-11-06).
    """
    from oreum.data import refs
    from oreum.plan.check import analyzable
    from oreum.spec import load_spec

    datasets = [d for d in load_spec() if d.metrics and analyzable(d)]
    metrics = sorted({m for d in datasets for m in d.metrics})
    return sorted(refs.emd()["emd_nm"]), [d.id for d in datasets], metrics


EMD_NAMES, DATASET_IDS, METRIC_IDS = _choices()
_DATE = {"type": "string", "format": "date"}
_TARGET = {
    "type": "object",
    "properties": {
        "emd_nm": {"type": "string", "enum": EMD_NAMES, "description": "행정동(읍면동) 이름"},
        "start": {**_DATE, "description": f"시작일 {DATE_HINT} (현황이면 조회 시작일)"},
        "end": {**_DATE, "description": f"종료일 {DATE_HINT}"},
    },
    "required": ["emd_nm", "start", "end"],
    "additionalProperties": False,
}
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["single", "multi", "staggered", "status", "islandwide"]},
        "metric_id": {
            "type": "string",
            "enum": METRIC_IDS,
            "description": "search_spec 결과의 metrics 중 하나",
        },
        "dataset_ids": {
            "type": "array",
            "items": {"type": "string", "enum": DATASET_IDS},
            "description": "예: hub:583",
        },
        "period": {"type": "string", "enum": ["D", "M"], "description": "데이터의 기간 단위"},
        "targets": {
            "type": "array",
            "items": _TARGET,
            "description": "대상 읍면동 (최대 4곳). 제주 전체면 빈 배열",
        },
        "period_range": {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {"start": _DATE, "end": _DATE},
                    "required": ["start", "end"],
                    "additionalProperties": False,
                },
                {"type": "null"},
            ],
            "description": f"제주 전체(islandwide)일 때만 분석 기간 {DATE_HINT}. 그 밖에는 null",
        },
        "direction": {
            "type": "string",
            "enum": ["two", "up", "down"],
            "description": "기대 방향을 미리 밝혔으면 up/down",
        },
        "commercial": {"type": "boolean", "description": "가게 홍보 등 영리 목적이면 true"},
        "rain_use": {
            "type": "boolean",
            "description": "강수 자료로 비 온 날 민감도를 볼지 (일 단위 효과면 true 권장)",
        },
        "filters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "column": {
                        "type": "string",
                        "description": "search_spec 결과 dims의 영문 이름 (= 앞부분)",
                    },
                    "contains": {"type": "string", "description": "이 칸에 들어 있어야 할 말, 예: 한식"},
                },
                "required": ["column", "contains"],
                "additionalProperties": False,
            },
            "description": "센터 데이터를 업종 등으로 거를 때만 (최대 3개). 그 밖에는 빈 배열",
        },
        "focus": {
            "type": "string",
            "enum": ["trend", "when", "where", "size"],
            "description": (
                "현황(status) 보고서가 먼저 답할 것: when 시기(언제 많은지), where 지역 비교(두 곳 이상), "
                "size 규모(몇 명·얼마), 그 밖과 효과 판정은 trend"
            ),
        },
    },
    "required": [
        "kind",
        "metric_id",
        "dataset_ids",
        "period",
        "targets",
        "period_range",
        "direction",
        "commercial",
        "rain_use",
        "filters",
        "focus",
    ],
    "additionalProperties": False,
}
SCHEMAS = {
    "search_spec": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "source": {"type": "string", "enum": ["hub", "center", "any"]},
        },
        "required": ["query", "source"],
        "additionalProperties": False,
    },
    "plan_check": PLAN_SCHEMA,
    "ask_user": {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "options": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["question", "options"],
        "additionalProperties": False,
    },
    "submit_plan": PLAN_SCHEMA,
}
NUDGE = (
    "도구 없이 쓴 글은 사용자에게 보이지 않습니다. 계획은 submit_plan으로 제출하고, "
    "확정할 수 없는 것이 있거나 사용자에게 알릴 것이 있으면 ask_user로 물어 주세요."
)
MAX_NUDGES = (
    2  # 도구 없이 글로만 답할 때 재촉 횟수. 넘으면 폼 (전에는 1번이라 «카페 창업»에서 바로 폼으로 갔음)
)
FormReason = Literal[
    "LLM_UNAVAILABLE", "LLM_AUTH", "LLM_OFFLINE", "LLM_RATE", "LLM_MODEL", "LLM_ERROR",
    "LLM_REFUSAL", "LLM_MAX_TOKENS",
    "LIMIT_TOOLS", "LIMIT_TIME", "LIMIT_REVISIONS", "LIMIT_ASKS", "NO_SUBMIT",
]  # fmt: skip
MAX_ASKS = 8  # 되묻기 상한 (질문 하나에). 판정 규칙이 아니라 대화가 끝없이 이어지지 않게 하는 안전장치
# 기간을 말하지 않은 현황 계획을 코드가 옮겼을 때 점검 결과에 붙이는 말 (AI에게, 사용자에게 보이지 않음)
PERIOD_MOVED = (
    "사용자가 기간을 말하지 않았고 계획의 기간이 자료 끝을 넘어, 자료가 있는 최근 기간({start} ~ {end})으로 "
    "옮겨 점검했습니다. 같은 계획을 제출하면 이 기간으로 들어가고, 화면이 사용자에게 알립니다. "
    "기간 때문에 되묻지 않아도 됩니다."
)


def tool_defs(version: str = "v1") -> list[dict]:
    """회사와 상관없는 도구 정의 (이름·설명·스키마). 회사별 모양은 oreum.llm.providers가 만듭니다."""
    desc = tool_descriptions(version)
    return [{"name": n, "description": desc[n], "schema": s} for n, s in SCHEMAS.items()]


def tools(version: str = "v1") -> list[dict]:
    """Anthropic 모양 도구 정의 (시험·확인용)."""
    return AnthropicConversation(None, "", "", 0, "", tool_defs(version)).tools


@dataclass(frozen=True)
class AskUser:
    question: str
    options: list[str]


@dataclass
class LoopResult:
    status: Literal["submitted", "ask_user", "form_mode"]
    draft: PlanDraft | None = None
    check: PlanCheck | None = None
    ask: AskUser | None = None
    reason: FormReason | None = None
    revisions: list[Revision] = field(default_factory=list)
    tool_calls: int = 0
    llm_calls: list[LlmCall] = field(default_factory=list)
    log: list[str] = field(default_factory=list)  # 화면의 «Agent 기록»: 어떤 도구를 불러 무엇을 확인했는지
    # 기간을 말하지 않은 현황 계획을 코드가 자료가 있는 최근 기간으로 당겼으면 그 (시작, 끝). 계획 메모가 알림
    moved: tuple[date, date] | None = None


def center_periods() -> list[str]:
    """AI 머리말용 센터 데이터 기간. 명세(spec_dict)에서 만들어 계획 점검과 같은 기준을 씁니다.
    _v01·_v02는 한 줄로 묶습니다. 예: «내국인 유동인구(읍면동), 일: v01 2017-01~2025-04, v02 2025-05~».
    예전엔 카드·포스만 손으로 적어 AI가 유동인구 v02(2025-05~)를 몰랐고, 2025년 방어축제를 선택지에서
    뺐음 (2026-11-09)."""
    from oreum.plan.check import analyzable

    groups: dict[str, list] = {}
    for d in load_spec():
        if d.source == "center" and d.metrics and analyzable(d):
            groups.setdefault(re.sub(r"_v\d+$", "", d.name_ko), []).append(d)
    out = []
    for name, ds in groups.items():
        unit = "월" if ds[0].period == "M" else "일"

        def span(d) -> str:
            return f"{d.available_from or '?'}~{d.available_to or ''}"

        if len(ds) == 1:
            body = span(ds[0])
        else:
            body = ", ".join(f"{d.name_ko.rsplit('_', 1)[1]} {span(d)}" for d in ds)
        out.append(f"- {name}, {unit}: {body}")
    return out


def cn_lines() -> list[str]:
    """AI 머리말용 허브 외국인 유동인구(589) 안내. 내장 묶음이 없으면 빈 목록.

    프롬프트는 허브 데이터를 «인터넷 보충으로 늘릴 수 있는 내국인 유동인구» 하나로 알고 있어, 그대로 두면
    «외국인» 질문에 내국인 자료를 쓰거나, 내장 밖 기간에 보충을 켜라고 안내함.
    국가를 합친 묶음(pop_fs, 2026-11-17)이 있으면 «외국인»은 그 데이터로 바로 봅니다. 그 전에는 중국인
    자료뿐이라 «외국인»이라고만 하면 되물었음.
    """
    cov = bundle.coverage(name="pop_cn")
    if cov is None:
        return []
    hole = "".join(f", {a} ~ {b}은 허브에 자료 없음" for a, b in bundle.holes())
    fixed = f"(내장 데이터만 씀, 인터넷 보충으로 늘릴 수 없음{hole})"
    tail = [
        "- 국적을 말하지 않은 «방문객·관광객·사람»은 지금처럼 내국인 유동인구(hub:583)입니다.",
        "- 이 데이터에서 HUB_OFFLINE이나 DATA_HOLE(error)이 오면 «인터넷 보충 켜기»는 선택지에 넣지 않고, "
        "자료가 있는 기간으로 바꾸는 선택지를 줍니다.",
    ]
    fs = bundle.coverage(name="pop_fs")
    resident = []
    if bundle.coverage(name="pop_fl") is not None:
        resident = [
            "- 장기체류 외국인 거주인구(hub:590, 지표 pop_resident_fl): 그 지역에 머물러 사는 외국인"
            "(주민·근로자 등)입니다. 질문이 «외국인 주민·거주 외국인·사는 외국인»이면 이 데이터를 씁니다. "
            "날마다 거의 변하지 않는 값이라 행사·축제 효과를 물으면 이 데이터가 아니라 "
            "단기체류 외국인 방문인구를 씁니다.",
        ]
    if fs is None:
        return [
            f"허브 중국인 방문인구(hub:589, 지표 pop_visit_cn) 기간: {cov[0]} ~ {cov[1]} {fixed}",
            "- 외국인 전체가 아니라 중국인만 센 자료입니다. 질문이 «중국인»을 말하면 이 데이터를 씁니다.",
            "- 질문이 «외국인»이라고만 하면 정하지 말고 ask_user로 묻습니다: 중국인만 바로 보기(hub:589), "
            "외국인 전체를 센터 «단기체류 외국인 유동인구(읍면동)» CSV로 보기.",
            *tail,
        ]
    return [
        f"허브 외국인 유동인구 기간: {fs[0]} ~ {fs[1]} {fixed}",
        "- 단기체류 외국인 방문인구(hub:589-all, 지표 pop_visit_fs): 외국인 관광객 전체를 국가 구분 없이 "
        "더한 값입니다. 질문이 국가를 말하지 않고 «외국인·외국인 관광객·해외 관광객»이라고 하면 "
        "되묻지 말고 이 데이터를 씁니다.",
        "- 중국인 방문인구(hub:589, 지표 pop_visit_cn): 중국인만 센 값입니다. 질문이 «중국인»을 말하면 "
        "이 데이터를 씁니다.",
        "- 중국이 아닌 한 국가(일본인·미국인 등)만 센 자료는 없습니다. 그런 질문은 ask_user로 "
        "외국인 전체(hub:589-all)로 볼지 묻습니다.",
        *resident,
        *tail,
    ]


def _header(
    today: date, coverage: tuple[date, date] | None, purpose: str | None = None, offline: bool = False
) -> str:
    """첫 메시지 머리말: 오늘, 데이터마다 받을 수 있는 기간(«~»로 끝나면 지금도 갱신), 행사표, 활용 목적."""
    hub = f"{coverage[0]} ~ {coverage[1]} (내장 데이터)" if coverage else "내장 데이터 없음"
    if coverage and offline:  # 되물을 때부터 기간 밖임을 함께 알리게 (2026-11-08 시험셋 2 S-11)
        hub += ", 인터넷 보충 꺼짐: 이 기간 밖 허브 날짜는 지금 분석할 수 없음"
    lines = [f"오늘: {today}", f"허브 유동인구 데이터 기간: {hub}", *cn_lines(),
             "센터 데이터 기간 (CSV를 받아 분석, «~»로 끝나면 지금도 갱신):", *center_periods(),
             "행사표 (행사 날짜는 이 표를 따름):", *(f"- {x}" for x in refs.event_lines(today))]  # fmt: skip
    if purpose:
        lines.append(f"활용 목적: {purpose}")
    return "\n".join(lines)


class PlanSession:
    """질문 하나의 계획 루프. start() → (ask_user면 answer() 반복) → submitted 또는 form_mode."""

    def __init__(
        self,
        client: Any,
        rules: Rules,
        *,
        today: date | None = None,
        hub_coverage: tuple[date, date] | None = None,
        clock: Callable[[], float] = time.monotonic,
        provider: Provider | None = None,
        extra_check: Callable[[PlanDraft, PlanCheck], PlanCheck] | None = None,
        said_check: bool = True,
        commercial: bool = False,
        offline: bool | None = None,
    ) -> None:
        """extra_check: plan_check 뒤에 덧붙이는 점검 (인터넷 보충이 꺼졌을 때 pipeline.offline_check).
        said_check: 사용자가 말한 것과 계획을 견주는 점검 (plan.notes.said_problems, 2026-11-08).
        말한 날짜와 다르거나 말하지 않은 지역·행사 날짜를 정했으면 error로 돌려줘 AI가 고치거나 묻게 합니다.
        같은 문제는 한 대화에 한 번만 (사용자가 «응»이라 답해도 다시 막혀 되풀이하지 않게)."""
        self.client, self.rules, self.clock = client, rules, clock
        # 사용자가 화면에서 «영리 목적»을 체크함: AI가 commercial을 빠뜨려도 계획에는 반드시 넣음
        # (AI에게는 머리말로 알리지만, 사용자가 직접 고른 값을 AI의 답에 맡기지 않음)
        self.commercial = commercial
        self.extra_check = extra_check
        # 머리말에 «인터넷 보충 꺼짐»을 적을지. 주지 않으면 전처럼 extra_check가 있으면 꺼진 것으로 봄.
        # 화면은 보충을 켜도 점검을 붙이므로(허브에서 받지 않는 데이터가 있음) 따로 알려 줌 (2026-11-16)
        self.offline = extra_check is not None if offline is None else offline
        self.said_check = said_check
        self.said: list[str] = []  # 사용자가 쓴 글 (가린 질문 + 되묻기 답)
        self.asked: list[str] = []  # 사용자가 답한 AI 되묻기 질문 (그 속 지역·날짜는 확인된 것)
        self._said_raised: set[str] = set()
        # 가리기 전 글. «최근 12개월»은 숫자가 가려지면 기간을 말했는지 알 수 없어 그 판단에만 씀 (AI로 안 감)
        self._wrote: list[str] = []
        self.provider = provider or provider_of(rules.llm.model)
        self.today = today or date.today()
        self.coverage = hub_coverage if hub_coverage is not None else bundle.coverage()
        self.prompt_version = rules.llm.plan_prompt
        self.conv = None
        self.result = LoopResult(status="form_mode")
        self.question = ""
        self._pending: tuple[list[tuple[str, str, bool]], str] | None = (
            None  # ask_user 답을 기다리는 (다른 결과, id)
        )
        self._deadline = 0.0
        self._nudges = 0
        self._asks = 0  # 이 질문에서 되묻은 횟수
        self._round_tools = 0  # 사용자 답 한 번 사이의 도구 호출 수 (한도는 이것으로)
        self._round_revs = 0  # 이번 차례가 시작될 때의 revisions 수

    # ---------------------------------------------------------------- 진입점

    def start(self, question: str, purpose: str | None = None) -> LoopResult:
        """purpose: 첫 메시지 머리말의 «활용 목적» (화면에서 영리를 체크했을 때만 줌)."""
        self.question = mask_numbers(question)
        self.said, self.asked, self._wrote = [self.question], [], [question]
        self._new_round()
        if self.client is None:
            return self._form("LLM_UNAVAILABLE")
        # 기록은 사용자가 물은 말부터: 도구 기록만 있으면 무엇의 기록인지 알 수 없었음 (2026-11-16)
        self.result.log.append(f"질문: {self.question}")
        llm = self.rules.llm
        self.conv = conversation(
            self.provider,
            self.client,
            llm.model,
            llm.effort,
            llm.max_tokens,
            load_prompt(self.prompt_version),
            tool_defs(),
        )
        head = _header(self.today, self.coverage, purpose, offline=self.offline)
        self.conv.add_user(f"{head}\n\n질문: {self.question}")
        return self._run()

    def answer(self, text: str) -> LoopResult:
        """ask_user에 대한 사용자의 답으로 루프를 이어 갑니다."""
        if self._pending is None:
            raise RuntimeError("기다리는 질문이 없습니다")
        results, ask_id = self._pending
        self._pending = None
        if self.result.ask is not None:
            self.asked.append(self.result.ask.question)
        self.said.append(mask_numbers(text))
        self._wrote.append(text)
        self.result.log.append(f"답: {mask_numbers(text)}")
        answer = json.dumps({"answer": mask_numbers(text)}, ensure_ascii=False)
        self.conv.add_results([*results, (ask_id, answer, False)])
        self._new_round()  # 사용자가 답하는 데 쓴 시간·앞 차례의 도구 호출은 한도에 넣지 않음
        return self._run()

    def _new_round(self) -> None:
        self._deadline = self.clock() + self.rules.plan.max_seconds
        self._round_tools = 0
        self._round_revs = len(self.result.revisions)
        self._nudges = 0

    # ---------------------------------------------------------------- 루프

    def _form(self, reason: FormReason) -> LoopResult:
        self.result.status, self.result.reason, self.result.ask = "form_mode", reason, None
        return self.result

    def _call(self) -> Step | str:
        try:
            step = self.conv.send()
        except Exception as e:  # 키·연결·한도·서버 오류 등 → 폼 모드 (판정에는 영향 없음). 까닭은 화면에 알림
            return failure_code(e, f"계획 세우기, 모델 {self.rules.llm.model}")
        self.result.llm_calls.append(
            LlmCall(
                stage="plan", model=self.rules.llm.model, prompt_version=self.prompt_version,
                input_tokens=step.input_tokens, output_tokens=step.output_tokens, tool_calls=len(step.uses),
            )
        )  # fmt: skip
        return step

    def _run(self) -> LoopResult:
        plan_cfg = self.rules.plan
        while True:
            if self.clock() > self._deadline:
                return self._form("LIMIT_TIME")
            step = self._call()
            if isinstance(step, str):
                return self._form(step)
            if step.stop == "refusal":
                return self._form("LLM_REFUSAL")
            if step.stop == "max_tokens":
                return self._form("LLM_MAX_TOKENS")
            uses = step.uses
            if not uses:
                if self._nudges >= MAX_NUDGES:
                    return self._form("NO_SUBMIT")
                self._nudges += 1
                self.conv.add_user(NUDGE)
                continue

            results: list[tuple[str, str, bool]] = []
            ask: tuple[str, AskUser] | None = None
            for block in uses:
                self.result.tool_calls += 1  # 실행 기록용 전체 수
                self._round_tools += 1
                if self._round_tools > plan_cfg.max_tool_calls:
                    return self._form("LIMIT_TOOLS")
                if block.name == "ask_user":
                    self._asks += 1
                    if self._asks > MAX_ASKS:
                        return self._form("LIMIT_ASKS")
                    ask = (block.id, AskUser(block.input["question"], list(block.input["options"])))
                    self.result.log.append(f"되묻기: {ask[1].question}")
                    continue
                content, is_error, done = self._tool(block.name, block.input)
                if done:
                    self.result.status, self.result.reason, self.result.ask = "submitted", None, None
                    return self.result
                results.append((block.id, content, is_error))
                if len(self.result.revisions) - self._round_revs > plan_cfg.max_revisions:
                    return self._form("LIMIT_REVISIONS")
            if ask is not None:
                self._pending = (results, ask[0])
                self.result.status, self.result.ask = "ask_user", ask[1]
                return self.result
            self.conv.add_results(results)

    def _data_end(self, draft: PlanDraft) -> date | None:
        """그 계획의 데이터에 자료가 있는 마지막 날. 모르면(지금도 갱신되는 데이터) None.

        허브 데이터는 내장 기간의 끝: 인터넷 보충이 꺼져 있거나 보충하지 않는 데이터(중국인 방문인구)일 때만.
        보충을 켠 내국인 유동인구는 내장 밖도 허브에서 받으므로 끝을 모르는 것으로 봅니다.
        센터 데이터는 명세의 끝 달(available_to)이 있을 때 그 달 말일.
        """
        try:
            ds = get_spec(draft.dataset_ids[0])
        except KeyError:
            return None
        if ds.source == "hub":
            try:
                name = bundle.bundle_name(draft.metric_id)
            except KeyError:
                name = "pop"
            builtin = self.coverage if self.offline else None
            cov = builtin if name == "pop" else bundle.coverage(name=name)
            return cov[1] if cov else None
        last = series(ds.id)[-1]  # 판이 나뉜 데이터는 가장 새 판의 끝
        return data_end(last, self.today) if last.available_to else None

    def _recent_period(self, draft: PlanDraft) -> tuple[date, date] | None:
        """기간을 말하지 않은 현황 계획이 자료 끝을 넘으면, 자료가 있는 최근 같은 길이의 기간 (시작, 끝).

        프롬프트의 기본값은 «오늘 기준 지난달까지 최근 12개월»인데 내장 자료는 그보다 일찍 끝나서,
        기간을 말하지 않은 현황 질문마다 오류(HUB_OFFLINE 등)가 돌아가 AI가 되물었음 (2026-11-16).
        사용자가 기간을 말했거나(질문·답), 되묻기에서 확인받은 기간이면 건드리지 않습니다 (전처럼 되묻기).
        효과·제주 전체 계획, 지역마다 기간이 다른 계획도 건드리지 않습니다.
        """
        if draft.kind != "status" or says_time(" ".join([*self._wrote, *self.asked])):
            return None
        spans = {(t.start, t.end) for t in draft.targets}
        last = self._data_end(draft)
        if len(spans) != 1 or last is None:
            return None
        start, end = next(iter(spans))
        if end <= last:
            return None
        day = timedelta(days=1)
        if start.day == 1 and (end + day).day == 1:  # 달로 정한 기간: 자료가 다 있는 달까지, 같은 달 수
            month = pd.Period(last, "M") if (last + day).day == 1 else pd.Period(last, "M") - 1
            n = (pd.Period(end, "M") - pd.Period(start, "M")).n
            return (month - n).start_time.date(), month.end_time.date()
        return last - (end - start), last

    def _tool(self, name: str, args: dict) -> tuple[str, bool, bool]:
        """도구 실행 → (돌려줄 내용, 오류 여부, 계획 제출 완료 여부)."""
        if name == "search_spec":
            source = None if args.get("source") == "any" else args.get("source")
            hits = search_spec(args["query"], k=8, source=source)
            self.result.log.append(f"명세 검색: «{args['query']}» → 후보 {len(hits)}개")
            return json.dumps([h.model_dump(mode="json") for h in hits], ensure_ascii=False), False, False
        if name not in ("plan_check", "submit_plan"):
            return f"모르는 도구입니다: {name}", True, False
        try:
            if self.commercial:
                args = {**args, "commercial": True}
            # 비 확인도 AI의 답에 맡기지 않음: 일 단위 효과 계획이고 내장 강수 자료가 있으면 켬 (폼의 기본값과
            # 같은 함수). 강수 자료가 기간을 덮지 못하면 계획 점검이 전처럼 주의(RAIN_MISSING)를 냄
            if args.get("kind") in EFFECT_KINDS and rain_default(args.get("period", "")):
                args = {**args, "rain_use": True}
            draft = draft_from_form(args, self.question)
            asked_focus = args.get("focus", "trend")
            note = None
            if draft.focus != asked_focus and args.get("kind") == "status":  # 맞지 않는 초점은 추세로
                note = (
                    f"보고서 초점 «{msg.FOCUS_NAME.get(asked_focus, asked_focus)}»는 이 계획에 맞지 않아 "
                    f"«{msg.FOCUS_NAME['trend']}»로 둠"
                )
            elif draft.focus != "trend":
                note = f"보고서 초점: {msg.FOCUS_NAME[draft.focus]}"
            if note and note not in self.result.log:  # 점검·제출마다 같은 줄이 되풀이되지 않게
                self.result.log.append(note)
            moved = self._recent_period(draft)
            if moved is not None:
                span = {"start": moved[0].isoformat(), "end": moved[1].isoformat()}
                args = {**args, "targets": [{**t, **span} for t in args["targets"]]}
                draft = draft_from_form(args, self.question)
                self.result.log.append(
                    f"기간을 말하지 않아 자료가 있는 최근 기간으로 봄: {moved[0]} ~ {moved[1]}"
                )
            self.result.moved = moved
            # 되묻기 답에서 지역·행사가 처음 질문과 다른 것으로 바뀌었으면 질문 글에 답을 붙여 둠:
            # 보고서 제목과 AI 설명이 처음 질문의 이름을 실제 분석 대상처럼 쓰지 않게 (2026-11-16)
            later = " / ".join(self.said[1:])
            if topic_changed(draft, self.said[0], later):
                shown = topic_answer(self.said[1:])
                draft = draft.model_copy(update={"question": changed_question(self.said[0], shown)})
        except (ValueError, KeyError) as e:  # FormError, 날짜 형식 오류
            self.result.log.append(f"계획 형식 오류: {e}")
            return str(e), True, False
        check = plan_check(
            draft, self.rules, today=self.today, hub_coverage=self.coverage, filter_words="error"
        )
        if self.extra_check is not None:
            check = self.extra_check(draft, check)
        if self.said_check:
            extra = said_problems(draft, " ".join(self.said), self._said_raised, " ".join(self.asked))
            if extra:
                self._said_raised |= {x.code for x in extra}
                check = check.model_copy(update={"ok": False, "problems": [*check.problems, *extra]})
        self.result.draft, self.result.check = draft, check
        verb = "계획 제출" if name == "submit_plan" else "계획 점검"
        self.result.log.append(f"{verb}: {msg.check_log(check.problems)}")  # 코드 대신 한국어 이름
        if not check.ok:  # 점검에 걸린 초안 하나 = 고칠 차례 하나. max_revisions번을 넘게 걸리면 폼 모드
            codes = ", ".join(p.code for p in check.problems if p.severity == "error")
            n = len(self.result.revisions) + 1
            self.result.revisions.append(Revision(n=n, problem=codes, change="계획을 고쳐 다시 점검"))
        body = check.model_dump_json()
        if moved is not None:  # 점검만 한 AI가 같은 계획을 그대로 제출하면 되게, 옮긴 것을 알림
            note = PERIOD_MOVED.format(start=moved[0], end=moved[1])
            body = json.dumps({**json.loads(body), "period_moved": note}, ensure_ascii=False)
        if name == "submit_plan":
            if check.ok:
                return body, False, True
            return f"plan_check가 ok가 아니라 제출할 수 없습니다: {body}", True, False
        return body, False, False
