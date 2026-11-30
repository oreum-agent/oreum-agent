"""render_report — 결과 → 그림·표·한 장 보고서(docx)·반출 사유 문안. 파일을 쓰기 전에 gate(save)를 부릅니다.

그림은 메모리에서 png 바이트로 만들고, 그 메타데이터(y_axis, series_kind, numbers …)로 ArtifactBundle을 꾸려
gate에 넣습니다. 막히면 파일을 하나도 쓰지 않고 GateReport만 돌려줍니다 (골든셋 G-03·G-06).

설명 문장은 지금은 템플릿만 씁니다 (LLM 설명 단계는 계획 루프와 함께 붙임). 문장 속 숫자는 종류와 함께
TextArtifact.numbers에 남겨 gate가 읽습니다.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt, RGBColor

from oreum.analysis.facts import SMALL_RATIO, StatusFacts, dow_word, fmt_level
from oreum.gate import run_gate
from oreum.llm.explain import Explanation
from oreum.report import figures
from oreum.report import pdf as pdf_page
from oreum.report.pdf import Frame, report_pdf
from oreum.report.revisit import format_code
from oreum.rules import Rules
from oreum.schema.artifacts import (
    ArtifactBundle,
    FigureArtifact,
    GateReport,
    Number,
    TableArtifact,
    TextArtifact,
)
from oreum.schema.common import Bundle, Grade
from oreum.schema.results import AnomalyResult, EffectResult, IndexPoint, RegionStatus, StatusResult

# 보고서 문서의 색 (PDF와 같게: oreum/report/pdf.py)과 «데이터 제공» 자리의 로고
ACCENT_HEX = figures.ACCENT.lstrip("#").upper()
ACCENT_RGB = RGBColor.from_string(ACCENT_HEX)
GREY_RGB = RGBColor.from_string(pdf_page.FOOT.lstrip("#"))
BOX_HEX, ROW_HEX = pdf_page.BOX_BG.lstrip("#"), pdf_page.ROW_BG.lstrip("#")
LOGO_PATH = Path(__file__).with_name("assets") / "datahub_logo.png"

VERDICT_KO = {"strong": "근거 강함", "weak": "근거 약함", "none": "근거 없음", "undecidable": "판단 불가"}
REASON_KO = {
    "PRETREND_FAIL": "사건 전부터 대상 지역과 비교 지역의 흐름이 달랐습니다",
    "TARGET_SMALL": "대상 지역의 표본이 너무 작습니다",
    "FEW_COMPARISON": "비교할 지역이 3곳보다 적습니다",
    "FEW_PLACEBO": "비교할 수 있는 가짜 사건이 모자랍니다",
    "ALL_COHORTS_DROPPED": "모든 시행 묶음에 비교 지역이 모자랍니다",
}
DOWNGRADE_KO = {
    "PRETREND_BORDER": "사건 전부터 비교 지역과 흐름이 약간 달랐습니다 (한 단계 낮춤)",
    "RAIN_SHRINK": "비 온 날을 빼면 효과가 크게 줄었습니다 (한 단계 낮춤)",
    "RAIN_SIGN_FLIP": "비 온 날을 빼면 효과의 방향이 바뀌었습니다 (한 단계 낮춤)",
    "RAIN_MISSING": "강수 자료가 없어 비 온 날 민감도를 확인하지 못했습니다 (상한: 약함)",
    "RAIN_ALL_DAYS": "사건 기간 내내 비가 와 민감도를 확인할 수 없습니다 (상한: 약함)",
    "TEMPORAL_CAP": "같은 지역의 과거 기간과 비교했습니다 (상한: 약함)",
}


def pretrend_level(effect: EffectResult, rules) -> str | None:
    """사전 추세 검사 결과를 세 단계로: ok / border(경계, 한 단계 낮춤) / fail(판단 불가)."""
    if effect.pretrend is None:
        return None
    if not effect.pretrend.passed:
        return "fail"
    return "border" if effect.pretrend.p <= rules.verdict.pretrend_warn_p else "ok"


@dataclass
class ReportInput:
    run_id: str
    question: str
    grade: Grade
    dataset_name: str
    data_start: date
    data_end: date
    revisit_code: str
    bundle: Bundle = "A"
    synthetic: bool = False
    effect: EffectResult | None = None
    status: StatusResult | None = None
    anomaly: AnomalyResult | None = None
    event: tuple[date, date] | None = None
    add_level_figure: bool = False  # 시연(S-02): 묶음 A에 수준 그림을 더하면 G3로 막히는 장면
    explanation: Explanation | None = None  # LLM 설명 (없으면 템플릿 문장)
    compare_index: list[IndexPoint] | None = None  # 비교 지역 평균 지수 (효과 판정일 때)
    wide_index: list[IndexPoint] | None = None  # 보는 기간이 짧은 현황: 앞 자료까지의 지수 (그림 전용)
    view: tuple[date, date] | None = None  # wide_index 그림에 띠로 표시할 보는 기간
    summary: str = ""  # «한눈에 보기»의 대상 줄 (화면과 같은 꼴, oreum.pipeline.target_line)
    limits: list[str] = field(default_factory=list)  # 화면 «알아 둘 한계»와 같은 줄 (limits_for + 실행 안내)
    robust_line: str = ""  # 다르게 해 봐도 같은가 (민감도) 한 줄
    kind: str | None = None  # 계획의 분석 종류 («한눈에 보기»의 방법 줄. 없으면 방법 줄을 내지 않음)
    errors: list[str] = field(default_factory=list)  # 효과를 계산하지 못한 까닭 (Analysis.errors)
    # 지역이 여럿인 현황의 지역별 결과 (Analysis.regions). 있으면 문장·그림·표를 지역마다 냅니다
    regions: list[RegionStatus] = field(default_factory=list)
    # 현황에서 더 읽어 낸 값 (oreum.analysis.facts): 규모·시기·요일. region_facts는 regions와 같은 순서
    facts: StatusFacts | None = None
    region_facts: list[StatusFacts | None] = field(default_factory=list)
    unit: str | None = None  # 지표의 단위 («명»·«원»·«건»). 모르면 합계·평균을 말하지 않음
    sum_ok: bool = True  # 기간 합계를 말해도 되는 지표인가 (거주·근무인구 등은 평균만)
    focus: str = "trend"  # 현황 보고서의 초점 (계획의 focus): 첫 줄과 순서를 정함
    # 사건 앞뒤 그림의 값 (Analysis.event_path: 날짜, 대상 지수, 비교 지수, 차이 %). 한 사건의 효과 판정만
    event_path: list[tuple[date, float, float, float]] | None = None
    metric_name: str = ""  # 지표 이름 («방문인구»). 그림의 세로축 이름에 씀
    ai_work: str = ""  # AI가 계획을 세우며 한 일 한 줄 (화면이 넘김. 없으면 적지 않음)


@dataclass
class RenderResult:
    gate: GateReport
    files: list[Path] = field(default_factory=list)
    explanation: Explanation | None = None

    @property
    def written(self) -> bool:
        return bool(self.files)


def limits_for(dataset_id: str, kind: str) -> list[str]:
    """항상 보여 줄 한계. 유동인구 추정은 허브 유동인구에만, 다른 행사·번진 효과는 효과 판정에만."""
    from oreum.plan.check import EFFECT_KINDS
    from oreum.report import messages as msg

    # 허브 유동인구마다 «추정값» 한 줄 뒤에 붙는 한계: 누구를 센 값인지 헷갈리지 않게
    who = {
        "hub:583": [],
        "hub:589": [msg.LIMIT_CN_ONLY],
        "hub:589-all": [msg.LIMIT_FOREIGN_SHORT],
        "hub:590": [msg.LIMIT_FOREIGN_LONG],
    }
    out = [msg.LIMIT_POP_ESTIMATE, *who[dataset_id]] if dataset_id in who else []
    if kind in EFFECT_KINDS:
        out += [msg.LIMIT_OTHER_EVENTS, msg.LIMIT_SPILLOVER]
    return out


def source_label(inp: ReportInput, rules: Rules) -> str:
    start, end = inp.data_start.strftime("%Y.%m"), inp.data_end.strftime("%Y.%m")
    if inp.grade == "R":
        return rules.gate.source_label.format(dataset=inp.dataset_name, start=start, end=end)
    return f"제주데이터허브, {inp.dataset_name}({start}~{end})"


def explain_source_text(ex: Explanation | None) -> str:
    """설명 문장을 누가 썼는지 (NFR-18 사용 AI 명시). AI면 모델 이름까지, 아니면 문장 틀."""
    from oreum.llm import model_options
    from oreum.report import messages as msg

    if ex is None or ex.source != "llm":
        why = msg.EXPLAIN_FAIL.get(ex.reason or "") if ex else None  # AI를 부르다 실패했으면 까닭도
        return msg.EXPLAIN_BY_TEMPLATE_WHY.format(why=why) if why else msg.EXPLAIN_BY_TEMPLATE
    calls = [c for c in ex.llm_calls if c.stage == "explain"]
    model = calls[-1].model if calls else ""
    name = model_options().get(model, {}).get("name", model) or "AI"
    return msg.EXPLAIN_BY_AI.format(model=name)


def chance_k(e) -> int | None:
    """«가짜 사건까지 N+1번 중 k번꼴»의 k. 화면 타일·설명 문장·보고서가 같은 값을 씁니다."""
    if e.p is not None:
        return max(1, round(e.p * (e.n_placebo + 1)))
    return e.placebo_z_summary.rank if e.placebo_z_summary else None


def section_numbers(effect: bool, limits: bool) -> dict[str, int]:
    """번호 붙은 구획과 그 번호 (화면·보고서 공통). 효과 판정이 없으면(현황·제주 전체·효과를 못 낸 때)
    «근거»가 없고, 한계 줄이 없으면 «한계»가 없습니다. 마지막 구획은 이름만 화면 «보고서와 반출»,
    보고서 «출처와 재방문 코드»로 다릅니다.

    전에는 화면과 보고서가 따로 정해, 현황에서 화면은 «02 한계»인데 보고서는 «03 한계»였음 (2026-11-16).
    """
    keys = ["result", *(["evidence"] if effect else []), *(["limits"] if limits else []), "take"]
    return {key: no for no, key in enumerate(keys, 1)}


def _failed(kind: str | None, effect) -> bool:
    """효과 판정 계획인데 효과를 계산하지 못했나 (화면의 빨간 «효과는 판정할 수 없어요»)."""
    from oreum.plan.check import EFFECT_KINDS

    return effect is None and kind in EFFECT_KINDS


def _cautions(effect, kind: str | None, errors, doc: bool) -> list[tuple[str, str | None]]:
    """주의 줄에 올릴 것과 그 근거가 있는 구획 (없으면 None)."""
    from oreum.report import messages as msg

    if effect is None:
        if not _failed(kind, effect):
            return []
        unknown = msg.GLANCE_CAUTION_FAILED_UNKNOWN_DOC if doc else msg.GLANCE_CAUTION_FAILED_UNKNOWN
        # 까닭은 구획이 아니라 화면의 빨간 상자에 있음
        return [(msg.GLANCE_CAUTION_FAILED.format(why=why), None) for why in errors] or [(unknown, None)]
    out: list[tuple[str, str | None]] = []
    reasons = getattr(effect, "undecidable_reasons", None)
    if getattr(effect, "verdict", None) == "undecidable" and reasons:
        why = " / ".join(REASON_KO[r] for r in reasons)
        out.append((msg.GLANCE_CAUTION_UNDECIDABLE.format(why=why), "result"))
    rain = [c for c in effect.downgrades if c in ("RAIN_SHRINK", "RAIN_SIGN_FLIP")]
    out += [(DOWNGRADE_KO[c], "evidence") for c in rain]
    return out + [(line, "evidence") for line in effect.limitations]


def cautions(effect, *, kind: str | None = None, errors=(), doc: bool = False) -> list[str]:
    """«한눈에 보기»의 주의 줄에 올릴 것 (화면·보고서 공통).

    - 효과 판정 계획인데 효과를 계산하지 못했으면 그 까닭 (kind·errors)
    - 판정이 «판단 불가»면 그 까닭
    - 비 때문에 판정을 낮춘 까닭과 이번 분석의 한계 (화면 «믿어도 되나?»의 ⚠ 줄과 같은 것.
      사전 추세 경계·상한은 limitations에 이미 문장으로 있음)
    전에는 뒤의 것만 봐서, 효과를 못 냈거나 판단 불가여도 «따로 걸린 것은 없어요»였음 (2026-11-16).
    """
    return [text for text, _ in _cautions(effect, kind, errors, doc)]


def caution_line(
    effect,
    doc: bool = False,
    *,
    kind: str | None = None,
    errors=(),
    synthetic: bool = False,
    limits: bool = True,
) -> str:
    """주의 줄 한 문장: 첫째 것과 «이 밖에 n건», 없으면 «따로 걸린 것은 없어요».
    가상 데이터면 맨 앞에 실제 값이 아니라는 말을, 한계 구획이 있을 때(limits)만 «한계는 아래에»를 붙임.
    doc=True는 보고서 문서용 (합니다체). 화면은 해요체."""
    from oreum.report import messages as msg

    found = cautions(effect, kind=kind, errors=errors, doc=doc)
    if found:
        line = found[0] + (msg.GLANCE_CAUTION_MORE.format(n=len(found) - 1) if len(found) > 1 else "")
    else:
        line = msg.GLANCE_NO_CAUTION_DOC if doc else msg.GLANCE_NO_CAUTION
        if limits:
            line += msg.GLANCE_LIMITS_BELOW_DOC if doc else msg.GLANCE_LIMITS_BELOW
    if synthetic:
        line = f"{msg.GLANCE_SYNTHETIC_DOC if doc else msg.GLANCE_SYNTHETIC} {line}"
    return line


def headline(effect, doc: bool = False) -> str | None:
    """판정의 결론 문장 «사건 기간에 비교 지역보다 N% 많았어요». 판단 불가는 None.
    화면 판정 카드(app/views/result.py의 _headline)와 같은 문장이고, doc=True는 보고서용 합니다체."""
    from oreum.report import messages as msg

    if effect.verdict == "undecidable" or effect.effect_pct is None:
        return None
    way = "많았" if effect.effect_pct >= 0 else "적었"
    if effect.verdict == "none":
        text = msg.VERDICT_HEADLINE_NONE_DOC if doc else msg.VERDICT_HEADLINE_NONE
    else:
        text = msg.VERDICT_HEADLINE_DOC if doc else msg.VERDICT_HEADLINE
    return text.format(pct=abs(effect.effect_pct), way=way)


def region_numbers(r) -> str:
    """한 지역의 «전년 대비 +2.1%, 43곳 중 6위» (한눈에 보기의 결과 줄). 전년 대비가 없으면 그렇다고 씀."""
    from oreum.report import messages as msg

    s = r.status
    growth, pg = s.total_growth_pct, s.partial_growth
    if growth is not None:
        parts = [msg.GLANCE_REGION_GROWTH.format(pct=msg.signed(growth))]
    elif pg is not None:
        parts = [msg.GLANCE_STATUS_PARTIAL.format(pct=msg.signed(pg.pct), n=pg.months)]
    else:
        parts = [msg.GLANCE_REGION_NO_GROWTH]
    if s.rank is not None:
        parts.append(msg.GLANCE_STATUS_RANK.format(of=s.rank.of, rank=s.rank.value))
    return ", ".join(parts)


def _glance_result(
    effect, status, anomaly, failed: bool, limits_at: str | None, doc: bool, regions=()
) -> str:
    """«한눈에 보기»의 결과 줄: 규칙으로 만든 문장 (AI가 쓴 문장은 «결과» 구획 본문에만).
    효과 판정이면 판정과 결론 문장, 아니면 이례성 문장이나 전년 대비·순위.
    지역이 여럿인 현황(regions)은 지역마다 «애월읍 전년 대비 +2.1%, 43곳 중 6위»를 « / »로 잇습니다."""
    from oreum.report import messages as msg

    if regions and effect is None and anomaly is None:
        each = [msg.GLANCE_REGION.format(emd=r.emd_nm, numbers=region_numbers(r)) for r in regions]
        return msg.GLANCE_REGION_SEP.join(each)
    if effect is not None:
        text = headline(effect, doc)
        if text is None:  # 판단 불가: 까닭은 주의 줄에 (같은 문장을 두 줄에 되풀이하지 않음)
            text = msg.GLANCE_UNDECIDABLE_DOC if doc else msg.GLANCE_UNDECIDABLE
        return msg.GLANCE_VERDICT.format(verdict=msg.VERDICT_SHORT[effect.verdict], text=text)
    if anomaly is not None:
        return anomaly.wording
    parts = []
    if status is not None and status.total_growth_pct is not None:
        parts.append(msg.GLANCE_STATUS_GROWTH.format(pct=msg.signed(status.total_growth_pct)))
    elif status is not None and status.partial_growth is not None:
        pg = status.partial_growth
        parts.append(msg.GLANCE_STATUS_PARTIAL.format(pct=msg.signed(pg.pct), n=pg.months))
    if status is not None and status.rank is not None:
        parts.append(msg.GLANCE_STATUS_RANK.format(of=status.rank.of, rank=status.rank.value))
    numbers = ", ".join(parts)
    if failed:
        if numbers:
            return (msg.GLANCE_RESULT_FAILED_DOC if doc else msg.GLANCE_RESULT_FAILED).format(status=numbers)
        return msg.GLANCE_RESULT_FAILED_NONE_DOC if doc else msg.GLANCE_RESULT_FAILED_NONE
    if numbers:
        return numbers
    if limits_at:  # 까닭(전년 대비를 못 낸 까닭 등)이 실제로 있는 구획을 번호째 가리킴
        return (msg.GLANCE_STATUS_NONE_DOC if doc else msg.GLANCE_STATUS_NONE).format(section=limits_at)
    return msg.GLANCE_STATUS_NONE_PLAIN_DOC if doc else msg.GLANCE_STATUS_NONE_PLAIN


def glance_lines(
    *,
    target: str,
    kind: str | None,
    effect=None,
    status=None,
    anomaly=None,
    errors=(),
    synthetic: bool = False,
    limits: bool = True,
    doc: bool = False,
    regions=(),
    focus: str = "trend",
    facts: StatusFacts | None = None,
    region_facts=(),
    unit: str | None = None,
    grade: str = "R",
    sum_ok: bool = True,
) -> list[tuple[str, str, str | None]]:
    """«한눈에 보기» 네 줄(대상·방법·결과·주의)과 줄마다 근거가 있는 구획 이름 («02 근거», 없으면 None).

    화면(해요체)과 보고서(doc=True, 합니다체)가 이 함수 하나를 써서 같은 내용을 냅니다. 전에는 따로 만들어
    방법 줄은 보고서에 비교 방식만 있거나(현황은 아예 없음), 결과 줄은 보고서가 AI 문장을 쓰고, 대상 줄은
    꼴이 달랐음 (2026-11-16). limits는 한계 구획이 있는지 (section_numbers와 같은 값).
    regions는 지역이 여럿인 현황의 지역별 결과 (Analysis.regions): 결과 줄이 지역마다 나옵니다.
    focus는 현황 보고서의 초점 (계획의 focus): 추세가 아니면 «초점» 줄을 더하고, 결과 줄 맨 앞에 그 초점의
    답(가장 많은 달, 합계·평균)을 둡니다. 답할 값이 없으면 결과 줄은 지금과 같습니다 (facts … sum_ok는 그 값).
    """
    from oreum.report import messages as msg

    nos = section_numbers(effect is not None, limits)
    titles = {"result": msg.SECTION_RESULT, "evidence": msg.SECTION_EVIDENCE, "limits": msg.SECTION_LIMITS}

    def at(key: str | None) -> str | None:
        return msg.SECTION_LABEL.format(no=nos[key], name=titles[key]) if key in nos else None

    failed = _failed(kind, effect)
    rows: list[tuple[str, str, str | None]] = []
    if target:
        rows.append((msg.GLANCE_TARGET, target, None))
    if kind is not None:
        how = (msg.KIND_TEXT_DOC if doc else msg.KIND_TEXT)[kind]
        if effect is not None:
            how = f"{how}. {(msg.CHECK_LINE_ROUTE_DOC if doc else msg.CHECK_LINE_ROUTE)[effect.route]}"
        elif failed:
            how = f"{how}.{msg.GLANCE_HOW_FAILED_DOC if doc else msg.GLANCE_HOW_FAILED}"
        rows.append((msg.GLANCE_HOW, how, at("evidence")))
    result = _glance_result(effect, status, anomaly, failed, at("limits"), doc, regions)
    lead = focus_glance(focus, facts, regions, region_facts, unit, grade, sum_ok) if kind == "status" else ""
    if kind == "status" and focus in msg.FOCUS_TEXT and focus != "trend":
        # 답할 값이 없는 초점(센터 데이터의 규모, 달이 모자란 시기)은 그렇다고 알림: 전에는 «합계와 평균을
        # 먼저 답해요»라고 해 놓고 결과 줄은 추세 그대로였음 (2026-11-17 검토).
        # 지역 비교는 지역별 결과 줄이 답
        if lead or focus == "where":
            text = (msg.FOCUS_TEXT_DOC if doc else msg.FOCUS_TEXT)[focus]
        else:
            text = (msg.FOCUS_NO_ANSWER_DOC if doc else msg.FOCUS_NO_ANSWER).format(
                name=msg.FOCUS_NAME[focus]
            )
        rows.append((msg.GLANCE_FOCUS, text, None))
    if lead and effect is None and anomaly is None:
        has_numbers = bool(regions) or (
            status is not None and (status.total_growth_pct is not None or status.rank is not None)
        )
        if has_numbers:
            result = lead + (msg.GLANCE_REGION_SEP if regions else msg.GLANCE_FOCUS_SEP) + result
        elif at("limits"):  # 전년 대비·순위를 못 낸 까닭이 있는 곳은 그대로 가리킴
            tail = msg.GLANCE_FOCUS_NO_TREND_DOC if doc else msg.GLANCE_FOCUS_NO_TREND
            result = lead + tail.format(section=at("limits"))
        else:
            result = lead
    rows.append((msg.GLANCE_RESULT, result, at("result")))
    found = _cautions(effect, kind, errors, doc)
    line = caution_line(effect, doc, kind=kind, errors=errors, synthetic=synthetic, limits=limits)
    rows.append((msg.GLANCE_CAUTION, line, at(found[0][1]) if found else at("limits")))
    return rows


def template_texts(inp: ReportInput) -> list[tuple[str, list[Number]]]:
    """결과 → 문장과 그 안의 숫자(종류 포함). 인과 표현은 효과 판정에서만, 그것도 판정 단계와 함께."""
    out: list[tuple[str, list[Number]]] = []
    e = inp.effect
    if e is not None:
        if e.verdict == "undecidable":
            reasons = " / ".join(REASON_KO[r] for r in e.undecidable_reasons)
            out.append((f"{VERDICT_KO[e.verdict]}: {reasons}.", []))
        else:
            more = "많았습니다" if e.effect_pct >= 0 else "적었습니다"
            k = chance_k(e)
            nums = [Number(value=abs(e.effect_pct), kind="pct")]  # p는 «자세히»에만 (화면 설계 원칙 3)
            text = f"{VERDICT_KO[e.verdict]}: 사건 기간에 비교 지역보다 {abs(e.effect_pct):.1f}% {more}"
            if k is not None:  # 화면 타일과 같은 말로 (예전 «40개와 견주어 1위»는 지역 순위로 읽혔음)
                text += f" (실제 사건만큼 튀는 경우는 {e.n_placebo + 1}번 중 {k}번꼴)"
                nums += [Number(value=k, kind="rank"), Number(value=e.n_placebo + 1, kind="scalar")]
            out.append((text + ".", nums))
    s = inp.status
    lead = lead_fact(inp) if s is not None else None
    if lead is not None:  # 초점(시기·규모)에 답하는 문장이 틀 문장의 첫 줄
        out.append(lead)
    if s is not None and inp.regions:
        out += _region_texts(inp)
    elif s is not None:
        if s.total_growth_pct is not None:
            from oreum.report import messages as msg

            pct = abs(s.total_growth_pct)
            text = f"전년 같은 기간보다 {pct:.1f}% {msg.way(s.total_growth_pct)}습니다."
            out.append((text, [Number(value=pct, kind="growth")]))
        if s.rank is not None:
            nums = [Number(value=s.rank.value, kind="rank"), Number(value=s.rank.of, kind="scalar")]
            out.append((f"조회 기간 합계로 {s.rank.of}곳 가운데 {s.rank.value}위입니다.", nums))
    a = inp.anomaly
    if a is not None:
        out.append((f"{a.wording} (이례성 z = {a.island_z:.1f}).", [Number(value=a.island_z, kind="z")]))
    return out


def _region_texts(inp: ReportInput) -> list[tuple[str, list[Number]]]:
    """지역이 여럿인 현황의 틀 문장: 지역마다 한 문장(전년 대비·순위)을 이은 것과, 지역을 더한 값 한 문장.

    숫자의 종류는 지역이 하나일 때와 같습니다 (증감률 growth, 순위 rank, 견준 곳 수 scalar. 수준 값 없음).
    """
    from oreum.report import messages as msg

    way = msg.way

    each, nums = [], []
    for r in inp.regions:
        g, rank, pg = r.status.total_growth_pct, r.status.rank, r.status.partial_growth
        some = ""
        if g is not None:
            nums.append(Number(value=abs(g), kind="growth"))
        elif pg is not None:  # 기간 전체는 못 내도 자료가 있는 달끼리 비교한 값은 말함
            some = msg.REGION_TEXT_PARTIAL.format(n=pg.months, pct=abs(pg.pct), way=way(pg.pct))
            nums += [Number(value=pg.months, kind="scalar"), Number(value=abs(pg.pct), kind="growth")]
        if rank is not None:
            nums += [Number(value=rank.value, kind="rank"), Number(value=rank.of, kind="scalar")]
        if g is not None and rank is not None:
            text = msg.REGION_TEXT_BOTH.format(
                emd=r.emd_nm, pct=abs(g), way=way(g), of=rank.of, rank=rank.value
            )
        elif g is not None:
            text = msg.REGION_TEXT_GROWTH.format(emd=r.emd_nm, pct=abs(g), way=way(g))
        elif rank is not None:
            text = msg.REGION_TEXT_RANK.format(emd=r.emd_nm, of=rank.of, rank=rank.value)
            text += some or msg.REGION_TEXT_NO_GROWTH
        elif some:
            text = r.emd_nm + ":" + some
        else:
            continue
        each.append(text)
    out = [(" ".join(each), nums)] if each else []
    total = inp.status.total_growth_pct
    if total is not None:
        n = len(inp.regions)
        text = msg.REGIONS_SUM_TEXT.format(n=n, pct=abs(total), way=way(total))
        out.append((text, [Number(value=n, kind="scalar"), Number(value=abs(total), kind="growth")]))
    return out


# 초점 → 추이 그림 바로 뒤에 둘 표·그림 (보고서의 순서)
# (규모: 지역이 여럿이면 합계·평균이 든 지역 비교 표, 하나면 수준 그림)
FOCUS_FIRST = {
    "when": ("tbl_month", "tbl_dow"),
    "where": ("tbl_regions",),
    "size": ("tbl_regions", "fig_level"),
}
TABLE_ROWS = (
    24  # 표 그림 한 장의 줄 수. 넘으면 여러 장으로 나눔 (38달 표가 PDF 한 쪽을 넘겼음, 2026-11-17 검토)
)


def month_label(d: date) -> str:
    from oreum.report import messages as msg

    return msg.FACT_MONTH.format(y=d.year, m=d.month)


def shows_levels(grade: str) -> bool:
    """합계·평균 같은 수준 값을 글·표로 내도 되나. 공개 데이터(O등급)만 (센터 데이터는 gate G2가 막음)."""
    return grade == "O"


def fact_tiles(
    f: StatusFacts | None, unit: str | None, grade: str, sum_ok: bool = True
) -> list[tuple[str, str]]:
    """화면 타일 (이름, 값): 기간 합계·평균, 가장 많은 달·적은 달, 주말 ÷ 평일.
    센터 데이터(R등급)는 값 없이 달 이름과 «주말이 많음» 같은 말만. sum_ok가 거짓이면 합계를 뺌."""
    from oreum.report import messages as msg

    if f is None:
        return []
    out: list[tuple[str, str]] = []
    if shows_levels(grade) and unit is not None:
        if sum_ok:
            out.append((msg.FACT_TILE_TOTAL, f"{fmt_level(f.total)}{unit}"))
        out.append((msg.FACT_TILE_MEAN[f.period], f"{fmt_level(f.mean)}{unit}"))
    if f.peak is not None and f.low is not None:
        out.append((msg.FACT_TILE_PEAK, month_label(f.peak.month)))
        out.append((msg.FACT_TILE_LOW, month_label(f.low.month)))
    if f.weekend_ratio is not None:
        if shows_levels(grade):
            out.append((msg.FACT_TILE_DOW, msg.FACT_TILE_DOW_VALUE.format(ratio=f.weekend_ratio)))
        else:
            out.append((msg.FACT_TILE_DOW, msg.FACT_DOW_WORD[dow_word(f.weekend_ratio)]))
    return out


def _peak_values(f: StatusFacts, unit: str | None) -> tuple[str, list[Number]]:
    """가장 많은 달과 적은 달의 값·차이 (공개 데이터만). 차이가 작으면 배수 대신 %."""
    from oreum.report import messages as msg

    ratio, daily = f.peak_ratio, f.period == "D"
    if ratio is None:
        return "", []
    small, pct = ratio < SMALL_RATIO, (ratio - 1) * 100
    gap = Number(value=pct if small else ratio, kind="scalar")
    if not unit:  # 단위가 없거나 빈 글자(유동인구)면 값 없이 배수만: 숫자 뒤 조사(과·으로)가 값마다 달라짐
        text = (
            msg.FACT_PEAK_RATIO_SMALL_DOC.format(pct=pct)
            if small
            else msg.FACT_PEAK_RATIO_DOC.format(ratio=ratio)
        )
        return text, [gap]
    if small:
        form = msg.FACT_PEAK_VALUES_D_SMALL_DOC if daily else msg.FACT_PEAK_VALUES_M_SMALL_DOC
    else:
        form = msg.FACT_PEAK_VALUES_D_DOC if daily else msg.FACT_PEAK_VALUES_M_DOC
    text = form.format(pv=fmt_level(f.peak.mean), lv=fmt_level(f.low.mean), unit=unit, ratio=ratio, pct=pct)
    return text, [Number(value=f.peak.mean, kind="level"), Number(value=f.low.mean, kind="level"), gap]


def keyed_facts(inp: ReportInput) -> list[tuple[str, str, list[Number]]]:
    """현황 보고서 «결과»에 더하는 규칙 문장 (꼭지 이름, 문장, 그 안의 숫자). AI가 쓰지 않습니다.

    꼭지: size(규모) · peak(시기) · dow(요일). 지역이 여럿이면 peak·dow를 지역마다 한 문장에 씁니다.
    합계·평균은 수준 값(kind="level")이라 공개 데이터(O등급)에서만 씁니다. 센터 데이터(R등급)는 값을 쓰지 않고
    달 이름과 많고 적음만 써서, 이 문장들의 숫자 목록이 빕니다 (gate G2·G3에 걸릴 것이 없음).
    """
    from oreum.report import messages as msg

    f = inp.facts
    if f is None or inp.kind != "status":
        return []
    if inp.regions:
        return _region_keyed_facts(inp)
    open_, unit, daily = shows_levels(inp.grade), inp.unit, f.period == "D"
    out: list[tuple[str, str, list[Number]]] = []
    pg = inp.status.partial_growth if inp.status is not None else None
    if pg is not None:  # «늘었나»의 답: 기간 전체는 못 내도 남은 달끼리 비교한 값
        way = msg.way(pg.pct)
        text = msg.FACT_GROWTH_PARTIAL_DOC.format(of=pg.of, n=pg.months, pct=abs(pg.pct), way=way)
        nums = [Number(value=pg.of, kind="scalar"), Number(value=pg.months, kind="scalar"),
                Number(value=abs(pg.pct), kind="growth")]  # fmt: skip
        out.append(("growth", text, nums))
    if open_ and unit is not None:
        if inp.sum_ok:
            form = msg.FACT_SIZE_D_DOC if daily else msg.FACT_SIZE_M_DOC
            nums = [Number(value=f.total, kind="level"), Number(value=f.mean, kind="level")]
        else:  # 더하면 뜻이 없는 지표 (거주·근무인구, 이용자 수): 평균만
            form = msg.FACT_MEAN_D_DOC if daily else msg.FACT_MEAN_M_DOC
            nums = [Number(value=f.mean, kind="level")]
        text = form.format(total=fmt_level(f.total), mean=fmt_level(f.mean), unit=unit)
        if unit == "":  # 유동인구: 단위 없이 값만 말하고, 사람 수가 아님을 그 자리에서 알림
            text += msg.FACT_NOT_PEOPLE_DOC
        if f.gaps:
            text += (msg.FACT_GAPS_D_DOC if daily else msg.FACT_GAPS_M_DOC).format(n=f.gaps)
            nums.append(Number(value=f.gaps, kind="scalar"))
        out.append(("size", text, nums))
    if f.peak is not None and f.low is not None:
        text = (msg.FACT_PEAK_D_DOC if daily else msg.FACT_PEAK_M_DOC).format(
            peak=month_label(f.peak.month), low=month_label(f.low.month)
        )
        tail, nums = _peak_values(f, unit) if open_ else ("", [])
        text += tail
        if f.months_seen > len(f.months):  # 화면 안내와 같은 말을 보고서에도 (뺀 달이 있을 때만)
            text += msg.FACT_PEAK_PARTIAL_DOC
        elif f.gaps:  # 통째로 없는 달이 있음 (등급과 상관없이 알림: 값이 아니라 빠졌다는 사실)
            text += msg.FACT_PEAK_GAPS_DOC
        out.append(("peak", text, nums))
    if f.weekend_ratio is not None:
        ratio = f.weekend_ratio
        if not open_:
            out.append(("dow", msg.FACT_DOW_WORD_DOC[dow_word(ratio)], []))
        elif unit is not None:
            text = msg.FACT_DOW_VALUES_DOC.format(
                we=fmt_level(f.weekend_mean), wd=fmt_level(f.weekday_mean), unit=unit, ratio=ratio
            )
            nums = [
                Number(value=f.weekend_mean, kind="level"),
                Number(value=f.weekday_mean, kind="level"),
                Number(value=ratio, kind="scalar"),
            ]
            out.append(("dow", text, nums))
        else:
            out.append(("dow", msg.FACT_DOW_DOC.format(ratio=ratio), [Number(value=ratio, kind="scalar")]))
    return out


def fact_texts(inp: ReportInput) -> list[tuple[str, list[Number]]]:
    """keyed_facts의 문장과 숫자만 (보고서에 쓰는 순서 그대로)."""
    return [(text, nums) for _, text, nums in keyed_facts(inp)]


LEAD_KEY = {"when": "peak", "size": "size"}  # 초점 → 그 초점에 답하는 꼭지 (추세는 지금 문장이 답)


def _regions_size_lead(inp: ReportInput) -> tuple[str, list[Number]] | None:
    """지역이 여럿인 규모 초점의 첫 문장: 지역마다의 합계 (더하면 뜻이 없는 지표는 평균). 공개 데이터만."""
    from oreum.report import messages as msg

    pairs = _region_facts(inp)
    if not pairs or inp.unit is None or not shows_levels(inp.grade):
        return None
    values = [(r.emd_nm, f.total if inp.sum_ok else f.mean) for r, f in pairs]
    items = ", ".join(
        msg.GLANCE_FOCUS_SIZE_ITEM.format(emd=e, value=fmt_level(v), unit=inp.unit) for e, v in values
    )
    if inp.sum_ok:
        text = msg.FACT_REGIONS_SIZE_DOC.format(items=items)
    else:
        text = msg.FACT_REGIONS_MEAN_DOC.format(label=msg.FACT_TILE_MEAN[pairs[0][1].period], items=items)
    if inp.unit == "":  # 유동인구: 지역이 하나일 때처럼 사람 수가 아님을 그 자리에서 알림
        text += msg.FACT_NOT_PEOPLE_DOC
    return text, [Number(value=v, kind="level") for _, v in values]


def _regions_top_lead(inp: ReportInput) -> tuple[str, list[Number]] | None:
    """지역 비교 초점의 첫 문장: 어디가 가장 많고 적었나. 순위로 정하고 값은 쓰지 않음 (AI용 빈칸
    top_fact와 같은 규칙: 모든 지역에 순위가 있고 서로 달라야 함)."""
    from oreum.report import messages as msg

    ranked = sorted((r.status.rank.value, r.emd_nm) for r in inp.regions if r.status.rank is not None)
    if len(ranked) < 2 or len(ranked) != len(inp.regions) or len({v for v, _ in ranked}) != len(ranked):
        return None
    form = msg.FACT_REGIONS_TOP_TWO_DOC if len(ranked) == 2 else msg.FACT_REGIONS_TOP_DOC
    return form.format(top=ranked[0][1], bottom=ranked[-1][1]), []


def lead_fact(inp: ReportInput) -> tuple[str, list[Number]] | None:
    """초점에 답하는 규칙 문장 (틀 문장의 첫 줄이 됨). 초점이 추세이거나 답할 값이 없으면 None.

    지역이 여럿이면 규모는 지역마다의 합계, 지역 비교는 어디가 많았는지가 첫 줄입니다 (2026-11-18:
    요약과 표 순서만 초점을 따르고 본문은 추세와 같았음). 이 두 문장은 규칙 문장 목록(keyed_facts)에는
    넣지 않아, 초점이 다른 보고서와 AI가 쓴 본문 뒤에는 붙지 않습니다.
    """
    if inp.kind == "status" and inp.regions and inp.focus == "size":
        return _regions_size_lead(inp)
    if inp.kind == "status" and inp.regions and inp.focus == "where":
        return _regions_top_lead(inp)
    key = LEAD_KEY.get(inp.focus)
    return next(((text, nums) for k, text, nums in keyed_facts(inp) if k == key), None) if key else None


def rest_facts(inp: ReportInput) -> list[tuple[str, list[Number]]]:
    """«결과» 본문 뒤에 붙이는 규칙 문장. 본문이 틀 문장이면 맨 앞에 이미 쓴 초점 문장은 뺍니다
    (AI가 쓴 본문 뒤에는 AI가 쓰지 않은 값의 규칙 문장만 붙임: 같은 값을 두 번 말하지 않게)."""
    lead = lead_fact(inp)
    by_rule = inp.explanation is None or inp.explanation.source != "llm"
    skip = lead[0] if lead is not None and by_rule else None
    said = set() if by_rule else _said_by_ai(inp.explanation.slots_used)
    return [(text, nums) for key, text, nums in keyed_facts(inp) if text != skip and key not in said]


# 규칙 문장의 꼭지 → 같은 값을 말하는 AI 빈칸의 이름 머리 (지역별 빈칸은 뒤에 _a·_b가 붙음)
FACT_SLOT = {"size": "size_fact", "peak": "peak_fact", "dow": "weekend_fact"}


def _said_by_ai(slots_used) -> set[str]:
    """AI가 문장에 이미 쓴 값의 꼭지. 전에는 AI 문장 뒤에 규칙 문장을 모두 붙여, 합계·평균과 주말 배수가
    두 번 나왔음 (2026-11-18 사용자). AI가 쓰지 않은 값은 지금처럼 규칙 문장으로 남습니다."""
    return {key for key, slot in FACT_SLOT.items() if any(s.startswith(slot) for s in slots_used)}


def focus_glance(focus, facts, regions, region_facts, unit, grade, sum_ok) -> str:
    """«한눈에 보기» 결과 줄 맨 앞에 둘, 초점의 답. 답할 값이 없으면 빈 글자."""
    from oreum.report import messages as msg

    if focus == "when":
        if regions:
            items = [
                msg.FACT_REGIONS_PEAK_ITEM.format(emd=r.emd_nm, month=month_label(f.peak.month))
                for r, f in zip(regions, region_facts, strict=False)
                if f is not None and f.peak is not None
            ]
            return msg.GLANCE_FOCUS_WHEN_REGIONS.format(items=", ".join(items)) if items else ""
        if facts is not None and facts.peak is not None and facts.low is not None:
            return msg.GLANCE_FOCUS_WHEN.format(
                peak=month_label(facts.peak.month), low=month_label(facts.low.month)
            )
    if (
        focus == "size" and regions and unit is not None and shows_levels(grade)
    ):  # 지역마다의 합계 (없으면 평균)
        items = [
            msg.GLANCE_FOCUS_SIZE_ITEM.format(
                emd=r.emd_nm, value=fmt_level(f.total if sum_ok else f.mean), unit=unit
            )
            for r, f in zip(regions, region_facts, strict=False)
            if f is not None
        ]
        label = msg.FACT_TILE_TOTAL if sum_ok else msg.FACT_TILE_MEAN[facts.period if facts else "D"]
        return msg.GLANCE_FOCUS_SIZE_REGIONS.format(label=label, items=", ".join(items)) if items else ""
    if focus == "size" and not regions and facts is not None and unit is not None and shows_levels(grade):
        label, mean = msg.FACT_TILE_MEAN[facts.period], fmt_level(facts.mean)
        if not sum_ok:
            return msg.GLANCE_FOCUS_MEAN.format(label=label, mean=mean, unit=unit)
        return msg.GLANCE_FOCUS_SIZE.format(total=fmt_level(facts.total), label=label, mean=mean, unit=unit)
    return ""


def _region_facts(inp: ReportInput) -> list[tuple[RegionStatus, StatusFacts]]:
    """지역과 그 지역의 더 읽어 낸 값을 짝지음 (값이 없는 지역은 뺌)."""
    return [(r, f) for r, f in zip(inp.regions, inp.region_facts, strict=False) if f is not None]


def _region_keyed_facts(inp: ReportInput) -> list[tuple[str, str, list[Number]]]:
    """지역이 여럿인 현황: 가장 많은 달과 주말·평일을 지역마다. 합계·평균은 지역 비교 표(공개 데이터)에."""
    from oreum.report import messages as msg

    pairs = _region_facts(inp)
    out: list[tuple[str, str, list[Number]]] = []
    peaks = [
        msg.FACT_REGIONS_PEAK_ITEM.format(emd=r.emd_nm, month=month_label(f.peak.month))
        for r, f in pairs
        if f.peak is not None
    ]
    if peaks:
        text = msg.FACT_REGIONS_PEAK_DOC.format(items=", ".join(peaks))
        if any(f.months_seen > len(f.months) for _, f in pairs):
            text += msg.FACT_PEAK_PARTIAL_DOC
        elif any(f.gaps for _, f in pairs):
            text += msg.FACT_PEAK_GAPS_DOC
        out.append(("peak", text, []))
    dows = [(r.emd_nm, f.weekend_ratio) for r, f in pairs if f.weekend_ratio is not None]
    if dows and shows_levels(inp.grade):
        items = ", ".join(msg.FACT_REGIONS_DOW_ITEM.format(emd=e, ratio=v) for e, v in dows)
        nums = [Number(value=v, kind="scalar") for _, v in dows]
        out.append(("dow", msg.FACT_REGIONS_DOW_DOC.format(items=items), nums))
    elif dows:  # 센터 데이터: 값 없이 어느 쪽이 많은지만 (지역이 하나일 때와 같게)
        items = ", ".join(
            msg.FACT_REGIONS_DOW_WORD_ITEM.format(emd=e, word=msg.FACT_DOW_WORD[dow_word(v)]) for e, v in dows
        )
        out.append(("dow", msg.FACT_REGIONS_DOW_WORD_DOC.format(items=items), []))
    return out


def _fact_tables(inp: ReportInput, src: str) -> list[tuple[str, bytes, list[str]]]:
    """월별·요일별·지역 비교 표 그림 (id, png, 열 이름). 값이 든 표라 공개 데이터(O등급)에서만 만듭니다.
    월별 표가 TABLE_ROWS줄을 넘으면 tbl_month, tbl_month_2 …로 나눕니다."""
    from oreum.report import messages as msg

    f = inp.facts
    if f is None or inp.kind != "status" or not shows_levels(inp.grade):
        return []
    unit = f" ({inp.unit})" if inp.unit else ""
    mean_col = msg.FACT_TILE_MEAN[f.period] + unit
    total_col = [msg.FACT_COL_TOTAL + unit] if inp.sum_ok else []
    pairs = _region_facts(inp)
    none = msg.FACT_NONE
    out: list[tuple[str, bytes, list[str]]] = []

    def table(key: str, cells: list[list[str]], cols: list[str], title: str) -> None:
        parts = [cells[i : i + TABLE_ROWS] for i in range(0, len(cells), TABLE_ROWS)] or [cells]
        for i, part in enumerate(parts, 1):
            name = title if len(parts) == 1 else msg.FACT_TABLE_PART.format(title=title, i=i, n=len(parts))
            png = figures.text_table(part, cols, name, src, synthetic=inp.synthetic)
            out.append((key if i == 1 else f"{key}_{i}", png, cols))

    if pairs:  # 지역 비교: 지역마다 한 줄, 마지막 줄은 지역을 더한 값
        size_cols = [*total_col, mean_col] if inp.unit is not None else []
        cols = [msg.FACT_COL_REGION, *size_cols, msg.FACT_COL_GROWTH, msg.FACT_COL_RANK,
                msg.FACT_TILE_PEAK, msg.FACT_TILE_DOW]  # fmt: skip

        def row(name: str, status: StatusResult, ff: StatusFacts, total: float, mean: float) -> list[str]:
            growth, rank, ratio = status.total_growth_pct, status.rank, ff.weekend_ratio
            pg = status.partial_growth
            some = (
                none
                if pg is None
                else msg.FACT_GROWTH_PARTIAL_CELL.format(pct=msg.signed(pg.pct), n=pg.months)
            )
            size = [*([fmt_level(total)] if inp.sum_ok else []), fmt_level(mean)]
            size = size if inp.unit is not None else []
            return [
                name,
                *size,
                some if growth is None else msg.signed(growth),
                none if rank is None else msg.FACT_RANK_CELL.format(of=rank.of, rank=rank.value),
                none if ff.peak is None else month_label(ff.peak.month),
                none if ratio is None else msg.FACT_TILE_DOW_VALUE.format(ratio=ratio),
            ]

        cells = [row(r.emd_nm, r.status, ff, ff.total, ff.mean) for r, ff in pairs]
        # 합친 줄의 합계·평균은 지역 줄을 더한 값: 합친 계열은 한 지역이라도 빈 날이면 그날을 통째로 빼서,
        # 빈 날이 있는 지역이 끼면 지역 줄의 합과 달랐음 (2026-11-17 검토)
        both = (sum(ff.total for _, ff in pairs), sum(ff.mean for _, ff in pairs))
        cells.append(row(figures.SUM_COLUMN, inp.status, f, *both))
        table("tbl_regions", cells, cols, msg.FACT_TABLE_REGIONS)
        months = sorted({m.month for _, ff in pairs for m in ff.months})
        if len(months) >= 2:
            by = [{m.month: m.mean for m in ff.months} for _, ff in pairs]
            cells = [
                [month_label(m), *(fmt_level(col[m]) if m in col else none for col in by)] for m in months
            ]
            cols = [msg.FACT_COL_MONTH, *(r.emd_nm for r, _ in pairs)]
            table("tbl_month", cells, cols, msg.FACT_TABLE_MONTH_REGIONS[f.period] + unit)
        if all(ff.dow is not None for _, ff in pairs):
            names = msg.FACT_DOW_NAMES
            cells = [[d, *(fmt_level(ff.dow[i]) for _, ff in pairs)] for i, d in enumerate(names)]
            cols = [msg.FACT_COL_DOW, *(r.emd_nm for r, _ in pairs)]
            table("tbl_dow", cells, cols, msg.FACT_TABLE_DOW + unit)
        return out
    if len(f.months) >= 2:
        if f.period == "D":
            cols = [msg.FACT_COL_MONTH, *total_col, mean_col]
            cells = [
                [month_label(m.month), *([fmt_level(m.total)] if inp.sum_ok else []), fmt_level(m.mean)]
                for m in f.months
            ]
        else:
            cols = [msg.FACT_COL_MONTH, msg.FACT_COL_VALUE + unit]
            cells = [[month_label(m.month), fmt_level(m.total)] for m in f.months]
        table("tbl_month", cells, cols, msg.FACT_TABLE_MONTH[f.period])
    if f.dow is not None:
        cells = [[d, fmt_level(f.dow[i])] for i, d in enumerate(msg.FACT_DOW_NAMES)]
        table("tbl_dow", cells, [msg.FACT_COL_DOW, mean_col], msg.FACT_TABLE_DOW)
    return out


def template_explanation(inp: ReportInput) -> Explanation:
    """템플릿 문장을 설명 객체로 (LLM이 없거나 검사에 걸렸을 때)."""
    texts = template_texts(inp)
    nums = [n for _, ns in texts for n in ns]
    answer = texts[0][0] if texts else ""
    detail = " ".join(t for t, _ in texts[1:])
    limitations = list(inp.effect.limitations) if inp.effect else []
    return Explanation(answer, detail, limitations, nums, "template")


def _texts(inp: ReportInput) -> list[tuple[str, list[Number]]]:
    """보고서에 쓸 문장과 숫자. LLM 설명이 있으면 그것을, 없으면 템플릿."""
    ex = inp.explanation
    if ex is None:
        return template_texts(inp)
    return [(ex.answer, ex.numbers), (ex.detail, [])] if ex.detail else [(ex.answer, ex.numbers)]


def _index_title(inp: ReportInput) -> str:
    """지수 추이 그림 안의 제목: 그 그림이 말하는 것. 효과 판정이면 참고 그림임을, 현황이면 전년 대비를."""
    from oreum.report import messages as msg

    if inp.effect is not None:
        return msg.FIG_TITLE_WHOLE
    g = inp.status.total_growth_pct if inp.status is not None else None
    if g is not None and not inp.regions:
        return msg.FIG_TITLE_GROWTH.format(pct=abs(g), way=msg.way(g))
    return msg.FIG_TITLE_TREND


def _build(inp: ReportInput, rules: Rules) -> tuple[dict[str, bytes], list, list[str]]:
    """메모리에서 그림·표를 만들고 메타데이터를 남깁니다. 돌려주는 값: {id: png}, 산출물 목록, 범주화 기록."""
    src = source_label(inp, rules)
    pngs: dict[str, bytes] = {}
    arts: list = []
    notes: list[str] = []
    s = inp.status
    # 지역이 여럿인 현황: 같은 파일 이름·같은 종류(지수·증감률·수준)로, 지역마다 선·열·막대를 따로 그림.
    # 반출 점검이 보는 것(그림의 축 종류, 표의 계열 종류, 그린 칸의 최솟값)은 지역이 하나일 때와 같음
    from oreum.report import messages as msg

    regs = inp.regions if s is not None else []
    e = inp.effect
    # 수준 그림: 효과 판정 보고서에는 넣지 않음 (지수 그림과 같은 모양이라 새로 알게 되는 것이 없었음,
    # 2026-11-18 사용자). 센터 데이터의 묶음 B와 시연용은 그대로
    want_level = inp.bundle == "B" or inp.add_level_figure or (inp.grade == "O" and e is None)
    index_ok = s is not None and (inp.bundle == "A" or inp.grade == "O")
    if index_ok and e is not None and e.effect_pct is not None and inp.event_path and inp.event:
        title = msg.FIG_TITLE_EVENT.format(
            pct=abs(e.effect_pct), more="많았" if e.effect_pct >= 0 else "적었"
        )
        pngs["fig_event"] = figures.event_figure(
            inp.event_path, title, src, event=inp.event, effect_pct=e.effect_pct, synthetic=inp.synthetic,
            what=inp.metric_name, ticks=inp.grade == "O",
        )  # fmt: skip
        arts.append(
            FigureArtifact(id="fig_event", path="figures/fig_event.png", y_axis="index", source_label=src)
        )
    if index_ok:
        wide = bool(inp.wide_index)
        pngs["fig_index"] = figures.index_figure(
            inp.wide_index or s.index_series,
            _index_title(inp),
            src,
            event=inp.event,
            synthetic=inp.synthetic,
            compare=inp.compare_index,
            view=inp.view if inp.wide_index else None,
            ticks=inp.grade == "O",  # 공개 데이터만 지수 눈금 (센터 데이터는 눈금 없음)
            what=inp.metric_name,
            **({"regions": [(r.emd_nm, r.wide_index if wide else r.status.index_series) for r in regs]}
               if regs else {}),
        )  # fmt: skip
        arts.append(
            FigureArtifact(id="fig_index", path="figures/fig_index.png", y_axis="index", source_label=src)
        )
        if regs and (s.yoy or any(r.status.yoy for r in regs)):
            by = [(r.emd_nm, r.status.yoy) for r in regs]
            pngs["tbl_yoy"] = figures.growth_table(
                s.yoy, "전년 같은 달 대비", src, synthetic=inp.synthetic, regions=by
            )
            cols = ["월", *(r.emd_nm for r in regs), figures.SUM_COLUMN]
            arts.append(TableArtifact(id="tbl_yoy", path="tables/tbl_yoy.png", columns=cols,
                                      series_kind="growth"))  # fmt: skip
        elif s.yoy:
            pngs["tbl_yoy"] = figures.growth_table(s.yoy, "전년 같은 달 대비", src, synthetic=inp.synthetic)
            arts.append(TableArtifact(id="tbl_yoy", path="tables/tbl_yoy.png", columns=["월", "증감률"],
                                      series_kind="growth"))  # fmt: skip
    if s is not None and want_level:
        g = rules.gate
        png, drawn_min = figures.level_figure(
            s.level_series, msg.FIG_TITLE_LEVEL, src,
            min_cell=g.min_cell_count, small_label=g.small_cell_label, synthetic=inp.synthetic,
            **({"regions": [(r.emd_nm, r.status.level_series) for r in regs]} if regs else {}),
        )  # fmt: skip
        pngs["fig_level"] = png
        arts.append(FigureArtifact(id="fig_level", path="figures/fig_level.png", y_axis="level",
                                   source_label=src, min_cell_count=drawn_min))  # fmt: skip
        shown = [p for r in regs for p in r.status.level_series] if regs else s.level_series
        hidden = sum(1 for p in shown if (p.count if p.count is not None else p.value) < g.min_cell_count)
        if hidden:
            notes.append(
                f"fig_level: {g.min_cell_count} 미만 칸 {hidden}개를 «{g.small_cell_label}»으로 표시"
            )
    if e is not None and e.placebo_z and e.z is not None:
        k = chance_k(e)
        title = (
            msg.FIG_TITLE_PLACEBO.format(n=e.n_placebo + 1, k=k)
            if k is not None
            else msg.FIG_TITLE_PLACEBO_PLAIN
        )
        pngs["fig_placebo"] = figures.placebo_figure(e.placebo_z, e.z, title, src, synthetic=inp.synthetic)
        arts.append(
            FigureArtifact(id="fig_placebo", path="figures/fig_placebo.png", y_axis="stat", source_label=src)
        )
    for key, png, cols in _fact_tables(inp, src):
        pngs[key] = png
        arts.append(TableArtifact(id=key, path=f"tables/{key}.png", columns=cols, series_kind="level"))
    for i, (_, nums) in enumerate(_texts(inp)):
        arts.append(TextArtifact(id=f"txt_{i}", numbers=nums))
    for i, (_, nums) in enumerate(rest_facts(inp)):  # 규칙으로 쓴 규모·시기·요일 문장
        arts.append(TextArtifact(id=f"txt_fact_{i}", numbers=nums))
    return pngs, arts, notes


DOCX_FONT = "맑은 고딕"  # Windows 기본 한글 글꼴. 센터 PC(Windows 11)에 있음


def _korean_fonts(doc) -> None:
    """모든 글자 스타일의 한글(동아시아) 글꼴을 맑은 고딕으로.

    python-docx 기본 문서는 동아시아 글꼴이 비어 있어, Word가 영문 글꼴로 한글을 그리다 □로 보입니다
    (2026-11-04 깨끗한 Windows에서 확인).
    """
    for style in doc.styles:
        if not hasattr(style, "font"):
            continue
        style.font.name = DOCX_FONT
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(fonts)
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            fonts.set(qn(attr), DOCX_FONT)
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            fonts.attrib.pop(qn(attr), None)  # 테마 글꼴이 지정 글꼴보다 앞서므로 지움


def report_title(inp: ReportInput) -> str:
    """보고서 제목: 사용자가 적은 질문. 질문 없이 온 계획(폼·재방문 코드)은 지역과 지표.

    전에는 제목이 늘 «오름 보고서»라 첫 줄에서 무엇을 분석한 문서인지 알 수 없었음 (2026-11-17 사용자).
    """
    from oreum.report import messages as msg

    if not inp.question.startswith("("):
        title = inp.question
    else:
        # 대상 한 줄(«지역, 데이터 이름 지표, 기간»)에서 지역과 지표만: 데이터 이름까지 넣으면 제목이 두 줄
        parts = [p.strip() for p in (inp.summary or "").split(",") if p.strip()]
        if len(parts) > 1:
            parts[1] = parts[1].removeprefix(inp.dataset_name).strip() or parts[1]
            parts = [*parts[:2], msg.REPORT_TITLE_KIND.get(inp.kind or "", msg.REPORT_TITLE_EFFECT)]
        title = " ".join(parts[:3]) or msg.REPORT_KICKER
    return title + (" (가상 데이터)" if inp.synthetic else "")


def doc_sections(effect: bool, limits: bool) -> dict[str, int]:
    """보고서 문서의 구획 번호: 분석 개요 → 분석 결과 → (근거 자료) → (유의할 점) → 출처와 분석 방법.

    화면의 번호(section_numbers)와는 따로 갑니다: 문서는 «분석 개요»가 1번이고 이름도 문서답게 다릅니다.
    """
    keys = ["overview", "result", *(["evidence"] if effect else []), *(["limits"] if limits else []), "take"]
    return {key: no for no, key in enumerate(keys, 1)}


def report_frame(inp: ReportInput, src: str) -> Frame:
    """쪽마다 되풀이되는 머리띠·바닥글. 로고는 «데이터 제공» 자리에 (발행 기관이 아님).

    허브 데이터든 센터 데이터든 같은 로고를 씁니다: 제주데이터허브와 제주빅데이터센터는 같은 곳이라
    센터 CSV로 만든 보고서에만 로고가 빠져 보였음 (2026-11-18 사용자)."""
    from oreum.report import messages as msg

    who = src.split(",")[0].strip()
    logo = LOGO_PATH.read_bytes() if LOGO_PATH.exists() else None
    foot = msg.REPORT_FOOT.format(code=format_code(inp.revisit_code), run=inp.run_id)
    return Frame(
        kicker=msg.REPORT_KICKER, provider=msg.REPORT_PROVIDER.format(who=who), logo=logo, footer=foot
    )


def report_blocks(
    inp: ReportInput, texts: list[str], pngs: dict[str, bytes], limitations: list[str], src: str
) -> list[tuple[str, object]]:
    """보고서 내용을 차례대로: ("h1"|"h2"|"sub"|"p"|"bullet"|"cap"|"src", 글), ("img", png),
    ("rows", [(라벨, 글)]), ("box", (제목, [줄])).

    docx와 PDF가 같은 블록을 써서 두 파일의 내용이 어긋나지 않습니다 (2026-11-16 PDF를 더하며 나눔).
    짜임 (2026-11-17, 공공기관 분석 보고서의 관행을 따름): 제목 → 핵심 요약 상자 → 1. 분석 개요(표) →
    2. 분석 결과(문장, 번호 붙은 그림·표와 «자료:» 줄) → 유의할 점 → 출처와 분석 방법.
    """
    from oreum.report import messages as msg

    out: list[tuple[str, object]] = [("h1", report_title(inp))]
    if not inp.question.startswith("(") and inp.summary:
        # 되묻기에서 주제가 바뀌면 질문과 다른 것을 분석함: 제목 아래에 늘 실제 대상
        out.append(("sub", msg.REPORT_TARGET_DOC.format(target=inp.summary)))
    lines = glance_lines(
        target=inp.summary,
        kind=inp.kind,
        effect=inp.effect,
        status=inp.status,
        anomaly=inp.anomaly,
        errors=inp.errors,
        synthetic=inp.synthetic,
        limits=bool(limitations),
        doc=True,
        regions=inp.regions,
        focus=inp.focus,
        facts=inp.facts,
        region_facts=inp.region_facts,
        unit=inp.unit,
        grade=inp.grade,
        sum_ok=inp.sum_ok,
    )
    row = {label: text for label, text, _ in lines}
    # 핵심 요약: 결론과 주의할 점 (한눈에 보기의 «결과»·«주의» 줄), 효과 판정이면 다르게 해 봐도 같은지
    summary = [row[k] for k in (msg.GLANCE_RESULT, msg.GLANCE_CAUTION) if row.get(k)]
    if inp.robust_line:
        summary.append(inp.robust_line)
    out.append(("box", (msg.REPORT_SUMMARY, summary)))
    nos = doc_sections(inp.effect is not None, bool(limitations))
    head = {key: msg.REPORT_SECTION.format(no=no, name=msg.REPORT_SECTIONS[key]) for key, no in nos.items()}
    overview = [
        (label, text) for label, text, _ in lines if label not in (msg.GLANCE_RESULT, msg.GLANCE_CAUTION)
    ]
    overview += [(msg.REPORT_ROW_DATA, src), (msg.REPORT_ROW_CODE, format_code(inp.revisit_code))]
    out += [("h2", head["overview"]), ("rows", overview)]

    order = (
        "fig_event",
        "fig_placebo",
        "fig_index",
        "fig_level",
        "tbl_yoy",
        "tbl_regions",
        "tbl_month",
        "tbl_dow",
    )
    first = (
        FOCUS_FIRST.get(inp.focus, ()) if inp.kind == "status" else ()
    )  # 초점의 표·그림을 추이 그림 바로 뒤에
    order = (*order[:3], *first, *(k for k in order[3:] if k not in first))
    # 나눈 표(tbl_month_2 …)는 첫 장 바로 뒤에. 그림·표마다 번호 붙은 제목과 출처 줄
    figs: list[tuple[str, object]] = []
    count = {"fig": 0, "tbl": 0}
    for name in order:
        for k in pngs:
            if k != name and not k.startswith(f"{name}_"):
                continue
            kind = "tbl" if k.startswith("tbl_") else "fig"
            count[kind] += 1
            label = (msg.REPORT_TBL if kind == "tbl" else msg.REPORT_FIG).format(
                n=count[kind], title=msg.FILE_KIND.get(k, k)
            )
            figs += [("img", pngs[k]), ("cap", label)]  # 출처는 그림 안에 이미 적혀 있음
            read = msg.FIG_READ.get("fig_index_whole" if k == "fig_index" and inp.effect is not None else k)
            if read:  # 그림 바로 아래에 읽는 법 (번호 줄 다음)
                figs.append(("src", read))
    robust = [("p", inp.robust_line)] if inp.robust_line else []
    out.append(("h2", head["result"]))
    out += [("p", t) for t in texts]
    out += [("p", t) for t, _ in rest_facts(inp)]  # 규모·시기·요일 (규칙 문장)
    if inp.regions and "fig_index" in pngs:  # 지역별 선의 높낮이를 지역의 크기로 읽지 않게
        out.append(("p", msg.TREND_REGIONS_SIZE_DOC))
    if "evidence" in nos:  # 효과 판정: 그림과 «다르게 해 봐도 같은가»는 «근거 자료» 구획에
        out += [("h2", head["evidence"]), *robust, *figs]
    else:  # 현황·제주 전체: 그림을 «분석 결과» 안에
        out += [*robust, *figs]
    if "limits" in nos:
        out.append(("h2", head["limits"]))
        out += [("bullet", line) for line in limitations]
    out.append(("h2", head["take"]))
    if inp.ai_work:  # AI가 계획을 세우며 한 일 (AI를 쓰지 않은 보고서에는 없음)
        out.append(("p", inp.ai_work))
    out.append(("p", explain_source_text(inp.explanation)))
    out.append(("p", msg.JUDGE_NO_AI))
    out.append(("p", f"출처: {src}"))
    out.append(("p", f"재방문 코드: {format_code(inp.revisit_code)}"))
    return out


def _shade(par, fill: str, left: str | None = None) -> None:
    """문단 바탕색 (과 왼쪽 굵은 줄). python-docx에 없는 서식이라 XML을 직접 넣습니다."""
    ppr = par._p.get_or_add_pPr()
    if left:
        bdr = ppr.makeelement(qn("w:pBdr"), {})
        bdr.append(bdr.makeelement(qn("w:left"), {qn("w:val"): "single", qn("w:sz"): "18", qn("w:space"): "6",
                                                  qn("w:color"): left}))  # fmt: skip
        ppr.append(bdr)
    ppr.append(
        ppr.makeelement(qn("w:shd"), {qn("w:val"): "clear", qn("w:color"): "auto", qn("w:fill"): fill})
    )


# w:pPr 안에서 w:pBdr보다 앞에 와야 하는 것들 (순서가 틀리면 Word가 «읽을 수 없는 내용»이라며 고치려 듦)
_BEFORE_BORDER = ("pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
                  "suppressLineNumbers")  # fmt: skip


def _rule_below(par, color: str, size: str = "6") -> None:
    ppr = par._p.get_or_add_pPr()
    bdr = ppr.makeelement(qn("w:pBdr"), {})
    bdr.append(bdr.makeelement(qn("w:bottom"), {qn("w:val"): "single", qn("w:sz"): size, qn("w:space"): "2",
                                                qn("w:color"): color}))  # fmt: skip
    at = sum(1 for el in ppr if el.tag.split("}")[1] in _BEFORE_BORDER)
    ppr.insert(at, bdr)


def _field(par, code: str, size: float, color: RGBColor) -> None:
    """쪽 번호 같은 필드 (PAGE, NUMPAGES)."""
    run = par.add_run()
    run.font.size, run.font.color.rgb = Pt(size), color
    for kind, text in (("begin", None), (None, code), ("end", None)):
        if kind:
            run._r.append(run._r.makeelement(qn("w:fldChar"), {qn("w:fldCharType"): kind}))
        else:
            el = run._r.makeelement(qn("w:instrText"), {})
            el.text = text
            run._r.append(el)


def _styled(par, text: str, size: float, color: RGBColor | None = None, bold: bool = False):
    run = par.add_run(text)
    run.font.size, run.bold = Pt(size), bold
    if color is not None:
        run.font.color.rgb = color
    return run


def _docx_frame(doc, frame: Frame) -> None:
    """A4와 여백, 쪽마다 머리띠·바닥글 (PDF와 같은 자리). 전에는 Word 기본 양식(레터 용지)이라 PDF와
    모양이 달랐음 (2026-11-17 사용자 제보)."""
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Pt(pdf_page.MARGIN_X)
    sec.top_margin, sec.bottom_margin = Pt(pdf_page.MARGIN_TOP), Pt(pdf_page.MARGIN_BOTTOM)
    sec.header_distance, sec.footer_distance = Pt(28), Pt(28)
    width = Pt(pdf_page.CONTENT_W)
    head = sec.header.paragraphs[0]
    head.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
    _styled(head, frame.kicker, 9, ACCENT_RGB, bold=True)
    _styled(head, "\t" + frame.provider + ("  " if frame.logo else ""), 8.5, GREY_RGB)
    if frame.logo:
        head.add_run().add_picture(io.BytesIO(frame.logo), height=Pt(pdf_page.LOGO_H))
    _rule_below(head, ACCENT_HEX, "10")
    foot = sec.footer.paragraphs[0]
    foot.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
    _styled(foot, frame.footer + "\t- ", 8.5, GREY_RGB)
    _field(foot, "PAGE", 8.5, GREY_RGB)
    _styled(foot, " / ", 8.5, GREY_RGB)
    _field(foot, "NUMPAGES", 8.5, GREY_RGB)
    _styled(foot, " -", 8.5, GREY_RGB)


def _docx(
    inp: ReportInput, texts: list[str], pngs: dict[str, bytes], limitations: list[str], src: str
) -> bytes:
    doc = Document()
    _korean_fonts(doc)
    doc.core_properties.created = datetime(2026, 1, 1)  # 같은 입력이면 같은 파일이 되도록 고정
    doc.styles["Normal"].font.size = Pt(10.5)
    _docx_frame(doc, report_frame(inp, src))
    marks = "①②③④⑤⑥⑦⑧⑨"
    for kind, value in report_blocks(inp, texts, pngs, limitations, src):
        if kind == "img":
            doc.add_picture(io.BytesIO(value), width=Inches(6))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind in ("h1", "h2"):
            par = doc.add_heading(value, level=int(kind[1]))
            for run in par.runs:  # PDF와 같은 크기·색
                run.font.size, run.font.color.rgb = Pt(18 if kind == "h1" else 13), ACCENT_RGB
            if kind == "h2":
                _rule_below(par, ACCENT_HEX)
        elif kind == "sub":
            _styled(doc.add_paragraph(), value, 10, GREY_RGB)
        elif kind == "cap":
            par = doc.add_paragraph()
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            par.paragraph_format.space_after = Pt(0)
            _styled(par, value, 9.5, bold=True)
        elif kind == "src":
            _styled(doc.add_paragraph(), value, 8.5, GREY_RGB)
        elif kind == "box":
            title, lines = value
            rows = [(title, True), *[(f"{marks[i % len(marks)]} {s}", False) for i, s in enumerate(lines)]]
            for i, (text, head) in enumerate(rows):
                par = doc.add_paragraph()
                _shade(par, BOX_HEX, ACCENT_HEX)  # 바탕·테두리를 먼저 (문단 서식의 순서: 테두리 → 간격)
                par.paragraph_format.space_after = Pt(8 if i == len(rows) - 1 else 0)
                _styled(par, text, 10.5, ACCENT_RGB if head else None, bold=head)
        elif kind == "rows":
            table = doc.add_table(rows=len(value), cols=2, style="Table Grid")
            for cells, (label, text) in zip(table.rows, value, strict=True):
                cells.cells[0].width, cells.cells[1].width = Inches(1.1), Inches(5.4)
                cells.cells[0].text, cells.cells[1].text = label, text
                cells.cells[0].paragraphs[0].runs[0].bold = True
                tcpr = cells.cells[0]._tc.get_or_add_tcPr()
                tcpr.append(tcpr.makeelement(qn("w:shd"), {qn("w:val"): "clear", qn("w:color"): "auto",
                                                           qn("w:fill"): ROW_HEX}))  # fmt: skip
        else:
            doc.add_paragraph(value, style="List Bullet" if kind == "bullet" else None)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _export_reason(inp: ReportInput, files: list[str], src: str) -> str:
    """반출 신청 사유 문안 (파일마다 «파일명 / 출처 / 분석 방식 / 활용 사유»)."""
    how = {
        "fig_event": "응용집계(지수와 지역 간 차이 %) 시각화",
        "fig_index": "응용집계(지수) 시각화",
        "fig_level": "단순집계 시각화(10 미만 범주처리)",
        "tbl_yoy": "응용집계(증감률) 표 그림",
        "tbl_month": "단순집계(월별) 표 그림",
        "tbl_dow": "단순집계(요일별) 표 그림",
        "tbl_regions": "단순집계(지역 비교) 표 그림",
        "fig_placebo": "응용집계(검정 통계) 시각화",
        "report.docx": "응용집계 결과 보고서",
        "report.pdf": "응용집계 결과 보고서 (docx와 같은 내용)",
    }
    lines = [f"반출 신청 사유 — 오름 실행 {inp.run_id}", ""]
    for name in files:
        key = name if name.startswith("report.") else Path(name).stem
        lines.append(f"{name} / {src} / {how.get(key, '응용집계')} / 사업·행사 효과 판독 보고서 작성")
    return "\n".join(lines) + "\n"


def render_report(inp: ReportInput, rules: Rules, runs_dir: Path) -> RenderResult:
    """gate(save)를 통과하면 runs_dir/<run_id>/ 아래에 파일을 쓰고, 막히면 아무것도 쓰지 않습니다."""
    pngs, arts, notes = _build(inp, rules)
    bundle = ArtifactBundle(grade=inp.grade, bundle=inp.bundle if inp.grade == "R" else None, artifacts=arts)
    report, _ = run_gate(bundle, rules, "save")
    if notes:
        report = report.model_copy(update={"auto_fixes": [*report.auto_fixes, *notes]})
    if not report.passed:
        return RenderResult(gate=report)

    src = source_label(inp, rules)
    ex = inp.explanation
    limitations = ex.limitations if ex else (list(inp.effect.limitations) if inp.effect else [])
    limitations = list(dict.fromkeys([*limitations, *inp.limits]))  # 화면과 같은 한계 (겹치면 한 번)
    texts = [t for t, _ in _texts(inp)]
    out = runs_dir / inp.run_id
    written: list[Path] = []
    for a in arts:
        if a.id in pngs:
            path = out / a.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pngs[a.id])
            written.append(path)
    out.mkdir(parents=True, exist_ok=True)
    docx_path = out / "report.docx"
    docx_path.write_bytes(_docx(inp, texts, pngs, limitations, src))
    written.append(docx_path)
    # Word가 없는 PC에서도 열리게 같은 내용을 PDF로도 (센터 PC에 Word가 있는지 확인하지 못함, 2026-11-16)
    pdf_path = out / "report.pdf"
    frame = report_frame(inp, src)
    pdf_path.write_bytes(report_pdf(report_blocks(inp, texts, pngs, limitations, src), frame))
    written.append(pdf_path)
    if inp.grade == "R":
        reason = out / "export_reason.txt"
        names = [p.relative_to(out).as_posix() for p in written]
        reason.write_text(_export_reason(inp, names, src), encoding="utf-8", newline="\n")
        written.append(reason)
    return RenderResult(gate=report, files=written)
