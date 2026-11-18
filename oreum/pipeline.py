"""한 번의 실행 흐름: 잠긴 계획 → 패널 → 판정·현황·이례성 → 보고서·실행 기록 (기술 설계 5장).

화면(app/)은 이 모듈만 부릅니다. 패널(데이터 값)은 메모리에만 두고 파일로 저장하지 않습니다.
데이터는 내장 허브 데이터, 반입한 센터 CSV(profile_csv), 가상 데이터로 미리 보기 중 하나입니다.
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from oreum import __version__
from oreum.analysis.effect import (
    EffectInputError,
    Event,
    estimate_effect,
    estimate_staggered,
    event_path,
    falsify,
)
from oreum.analysis.facts import StatusFacts, has_total, llm_facts, status_facts, unit_of
from oreum.analysis.robust import Variant, agreement, robustness
from oreum.analysis.status import NoPeriodData, compute_anomaly, compute_status
from oreum.config import RUNS_DIR
from oreum.data import bundle, refs
from oreum.data.hub import HubCoverage, cached_pop, fetch_hub, quota_stop
from oreum.data.ingest import IngestError, center_panel, expected_months, months_text, read_notes
from oreum.data.synthetic import SynthConfig, make_panel, to_monthly
from oreum.llm.explain import build_payload, explain
from oreum.plan.check import FEW_POINTS, center_alternatives
from oreum.plan.downloads import download_table
from oreum.plan.mask import mask_numbers
from oreum.report import messages as msg
from oreum.report.messages import HUB_GAP_CENTER, HUB_GAP_NETWORK
from oreum.report.render import (
    RenderResult,
    ReportInput,
    limits_for,
    render_report,
    shows_levels,
    template_explanation,
)
from oreum.report.revisit import RevisitPlan, encode
from oreum.rules import Rules
from oreum.schema.common import Bundle
from oreum.schema.ingest import IngestManifest
from oreum.schema.plan import AnalysisPlan, PlanCheck, PlanDraft, Problem
from oreum.schema.results import AnomalyResult, EffectResult, IndexPoint, RegionStatus, StatusResult
from oreum.schema.run import LlmCall, RunRecord
from oreum.spec import get_spec, metric_label, series_name, spec_hash

EFFECT_KINDS = {"single", "multi", "staggered"}


class NotReady(Exception):
    """분석에 필요한 데이터가 아직 없음. code는 화면 문구를 고르는 데 씁니다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Analysis:
    plan: PlanDraft
    check: PlanCheck
    synthetic: bool
    grade: str
    dataset_name: str
    data_start: date
    data_end: date
    effect: EffectResult | None = None
    status: StatusResult | None = None
    anomaly: AnomalyResult | None = None
    event: tuple[date, date] | None = None
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # 한계로 보여 줄 것 (행정동을 못 찾은 행 등)
    compare_index: list[IndexPoint] | None = None  # 비교 지역 평균 지수 (지수 그림에 함께 그림)
    manifest: IngestManifest | None = None  # 반입한 센터 CSV 기록 (실행 기록용, 행 값 없음)
    robust: list[Variant] = field(default_factory=list)  # 다르게 해 봐도 같은가 (민감도)
    timings: dict[str, float] = field(default_factory=dict)  # 단계별 걸린 초 (실행 기록·기획서 실측용)
    no_yoy_gap: list[str] = field(default_factory=list)  # 빈 날 때문에 전년 대비를 못 낸 대상 지역 이름
    # 실제 사건의 경로 (날짜, 대상 지수, 비교 지역 평균 지수, 요일을 맞춘 격차 %). 화면 그림 전용
    event_path: list[tuple[date, float, float, float]] | None = None
    # 보는 기간이 짧은 현황의 추이 그림용: 받은 자료 처음부터의 지수(그린 기간 평균 = 100)와 보는 기간.
    # 월 단위 한 달 현황은 지수 계열이 점 하나라 추이가 보이지 않았음 (2026-11-16)
    wide_index: list[IndexPoint] | None = None
    view: tuple[date, date] | None = None
    synthetic_csv: bool = False  # 가상 표시가 «미리 보기»가 아니라 이름에 «_가상»이 든 CSV를 읽어서 켜짐
    # 지역이 여럿인 현황: 지역마다 따로 낸 결과 (전년 대비·순위·지수). status는 지금처럼 지역을 더한 값.
    # 전에는 더한 값 하나만 있어 «애월이 좋을까 한림이 좋을까»에 한 선·한 숫자만 나왔음 (2026-11-16)
    regions: list[RegionStatus] = field(default_factory=list)
    # 현황에서 더 읽어 낸 값 (규모·시기·요일). 현황 계획일 때만. region_facts는 regions와 같은 순서
    facts: StatusFacts | None = None
    region_facts: list[StatusFacts | None] = field(default_factory=list)


def status_range(plan: PlanDraft, check: PlanCheck) -> tuple[date, date]:
    """현황(전년 대비·순위)을 내는 기간. 현황·제주 전체는 보는 기간, 효과 판정은 분석에 쓴 조회 기간 전체.

    화면이 순위 옆에 «언제부터 언제까지의 합계인지»를 적을 때 같은 값을 씁니다.
    """
    r = plan.fetch_range if plan.kind in ("status", "islandwide") else check.fetch_range
    return r.start, r.end


BJD_MERGED = ("정방동", "천지동")  # 법정동 데이터로는 따로 셀 수 없는 행정동 (서귀동이 네 동에 걸침)


class _Clock:
    """단계별 걸린 시간(초, 소수 둘째 자리)을 모읍니다. «with clock("effect"): …»."""

    def __init__(self, into: dict[str, float]):
        self.into = into

    def __call__(self, name: str) -> _Clock:
        self.name = name
        return self

    def __enter__(self) -> None:
        self.t0 = time.perf_counter()

    def __exit__(self, *exc) -> None:
        self.into[self.name] = round(self.into.get(self.name, 0) + time.perf_counter() - self.t0, 2)


def _codes(plan: PlanDraft) -> list[str]:
    return [t.emd_cd for t in plan.targets] or list(refs.emd()["emd_cd"])


def hub_name(metric_id: str) -> str:
    """지표 → 내장 묶음 이름 (pop: 내국인 583, pop_cn: 중국인 방문 589). 묶음에 없는 지표는 pop."""
    try:
        return bundle.bundle_name(metric_id)
    except KeyError:
        return "pop"


def fetchable(metric_id: str) -> bool:
    """내장 기간 밖의 날을 허브에서 보충할 수 있는 지표인가.

    외국인 유동인구(589: 중국인, 국가를 합친 것)는 보충하지 않습니다: 하루 한도가 1,000회인 키로 앱에서
    받게 두면 몇 번의 분석으로 한도가 바닥나고, 허브가 내주지 않는 구간(2025-04~05)은 불러도 실패만 쌓임
    (2026-11-16).
    """
    return hub_name(metric_id) == "pop"


def _coverage(name: str) -> tuple[date, date] | None:
    return bundle.coverage() if name == "pop" else bundle.coverage(name=name)


def _outside_days(check: PlanCheck, cov: tuple[date, date] | None) -> list[date]:
    """받을 기간에서 분석에 쓰는 날 가운데 내장 기간 밖의 날 (보충하지 않는 데이터용)."""
    rng, last = check.fetch_range, date.today() - timedelta(days=1)
    days = pd.date_range(rng.start, min(rng.end, last), freq="D").date
    return [d for d in days if check.wanted(d) and not (cov and cov[0] <= d <= cov[1])]


def load_panel(
    plan: PlanDraft,
    check: PlanCheck,
    rules: Rules,
    *,
    synthetic: bool = False,
    manifest: IngestManifest | None = None,
    allow_network: bool = False,
):
    """계획 → (표준 패널, 강수 표 또는 None). 가상 미리 보기는 같은 기간의 가상 패널을 만듭니다.

    센터 데이터는 profile_csv로 반입한 파일(manifest)에서 읽습니다.
    """
    ds = get_spec(plan.dataset_ids[0])
    rng = check.fetch_range
    if synthetic:
        cfg = SynthConfig(
            start=rng.start, days=(rng.end - rng.start).days + 1, metric_id=plan.metric_id, source_id=ds.id
        )
        sp = make_panel(cfg, rules.seed)
        if ds.period == "M":
            return to_monthly(sp.panel).assign(grade=ds.grade), None
        return sp.panel.assign(grade=ds.grade), sp.rain
    if ds.source == "center":
        need = expected_months(plan, check)  # 판(_v01·_v02)마다 맡은 달 (oreum.spec.version_months)
        name = series_name(ds)
        if manifest is None or not any(f.dataset_id in need for f in manifest.files):
            raise NotReady("CENTER_INGEST", f"{name} 파일을 넣어 주세요 (센터에서 받은 CSV 폴더)")
        try:
            panel, unmapped = _center_series(manifest, need, plan)
        except IngestError as e:
            raise NotReady("CENTER_DATA", str(e)) from None
        panel.attrs["unmapped"] = unmapped
        absent = [t.emd_nm for t in plan.targets if t.emd_cd not in set(panel["emd_cd"])]
        if absent:  # 전에는 KeyError로 화면이 멈췄음 (2026-11-08 센터 21종 시험)
            raise NotReady("CENTER_DATA", f"{series_name(ds)} 파일에 {', '.join(absent)} 행이 없습니다. "
                                          "파일의 지역을 확인하거나 다른 지역을 골라 주세요")  # fmt: skip
        return panel, None
    name = hub_name(plan.metric_id)
    cov = _coverage(name)
    if cov is None or rng.start < cov[0] or rng.end > cov[1]:  # 내장 데이터 밖 → 캐시·허브 보충
        if name != "pop":  # 보충하지 않는 데이터: 쓰는 날이 모두 내장 안이면 그대로, 아니면 아래에서 막음
            hub = HubCoverage(coverage=cov, days_missing=_outside_days(check, cov))
            extra = None
        else:
            hub = fetch_hub(rng.start, rng.end, allow_network=allow_network, wanted=check.wanted)
            extra = cached_pop(rng.start, rng.end) if not hub.days_missing else None
        if not hub.days_missing:
            panel = bundle.load_pop(plan.metric_id, rng.start, rng.end, extra=extra)
            panel.attrs["hub_note"] = (
                f"허브에서 {hub.calls_used}회 호출로 보충했습니다" if hub.calls_used else None
            )
            return panel, _rain_for(plan, rng.start, rng.end)
        short = _short_start(plan, rules, cov)
        if short is not None:  # 앞쪽만 모자라고 판정에 꼭 필요한 기간은 있음 → 있는 만큼으로 분석
            panel = bundle.load_pop(plan.metric_id, short, rng.end)
            panel.attrs["hub_note"] = (
                f"비교에 쓸 앞 기간을 {rng.start}부터 잡았지만, "
                f"내장 데이터가 {short}부터라 그 뒤 기간만 썼습니다"
            )
            return panel, _rain_for(plan, short, rng.end)
        why = hub.note if allow_network else None  # 보충을 켰는데 못 받은 때만 그 까닭을 덧붙임
        raise NotReady("HUB_COVERAGE", " ".join(x for x in (gap_text(plan, rules, cov), why) if x))
    return bundle.load_pop(plan.metric_id, rng.start, rng.end), _rain_for(plan, rng.start, rng.end)


def _center_series(manifest: IngestManifest, need: dict[str, list[str]], plan: PlanDraft):
    """판마다 읽어 맡은 달만 남기고 잇습니다. 판이 하나면 그 판 그대로 (예전과 같음).
    겹치는 달(카드 2025-05~06)은 새 판만 씁니다: 같은 달이 두 번 더해지지 않게."""
    have = {f.dataset_id for f in manifest.files}
    parts, unmapped, read = [], 0, {}
    for ds_id, months in need.items():
        if ds_id not in have:
            continue  # 그 판 파일이 없으면 받기 화면이 빠진 달로 이미 알림
        panel, n = center_panel(manifest, ds_id, plan.metric_id, plan.filters)
        if len(need) > 1:
            panel = panel[pd.to_datetime(panel["date"]).dt.strftime("%Y-%m").isin(months)]
        for k, v in panel.attrs.get("read", {}).items():
            read[k] = read.get(k, 0) + v if isinstance(v, int) else v
        parts.append(panel)
        unmapped += n
    if len(parts) == 1:
        return parts[0], unmapped
    out = pd.concat(parts).sort_values(["date", "emd_cd"]).reset_index(drop=True)
    out.attrs["read"] = read
    return out, unmapped


def pre_event_days(rules: Rules) -> int:
    """효과 판정에 꼭 필요한 사건 전 일수 (비교 지역 고르기·사전 추세·기준 기간 중 가장 긴 것)."""
    w = rules.windows
    return max(w.corr_days, w.pretrend_days, w.baseline_days)


def gap_text(plan: PlanDraft, rules: Rules, cov: tuple[date, date] | None) -> str:
    """내장 데이터로 분석할 수 없는 이유를 사용자 말로 (무엇이 모자라고, 어떤 날짜면 되는지)."""
    have = f"{cov[0]}~{cov[1]}" if cov else "없음"
    if cov is None:
        return "내장 데이터가 없습니다."
    last = max(t.end for t in plan.targets) if plan.targets else plan.fetch_range.end
    if last > cov[1] or (plan.targets and min(t.start for t in plan.targets) < cov[0]):
        return f"사건·조회 기간이 내장 데이터({have}) 밖입니다."
    if plan.kind in EFFECT_KINDS:
        days = pre_event_days(rules)
        return (
            f"효과를 판정하려면 사건 시작 전 {days}일치 자료가 필요한데 내장 데이터가 {cov[0]}부터라 "
            f"모자랍니다. 내장 데이터로는 사건 시작이 {cov[0] + timedelta(days=days)} 이후인 경우만 "
            "판정할 수 있습니다."
        )
    if plan.kind == "islandwide":
        return f"제주 전체 이례성은 예년 같은 기간 자료가 필요한데 내장 데이터({have})로는 모자랍니다."
    return f"조회 기간이 내장 데이터({have}) 밖입니다."


def hub_gap(plan: PlanDraft, check: PlanCheck, rules: Rules) -> tuple[str | None, str | None]:
    """인터넷 보충 없이 내장 데이터(+받아 둔 캐시)만 쓸 때 (막을 이유, 알릴 안내). 계획 확인 화면용.

    분석 실행에서야 «덮지 않습니다»로 막히지 않도록 같은 판단을 미리 합니다 (2026-11-05 점검).
    """
    if get_spec(plan.dataset_ids[0]).source != "hub":
        return None, None
    name = hub_name(plan.metric_id)
    rng, cov = check.fetch_range, _coverage(name)
    if cov is not None and cov[0] <= rng.start and rng.end <= cov[1]:
        return None, None
    if name != "pop":
        missing = _outside_days(check, cov)
    else:
        missing = fetch_hub(rng.start, rng.end, allow_network=False, wanted=check.wanted).days_missing
    if not missing:
        return None, None
    if _short_start(plan, rules, cov) is not None:
        return None, f"내장 데이터({cov[0]}~{cov[1]})에 없는 앞쪽 기간은 빼고 분석합니다."
    return gap_text(plan, rules, cov), None


def hub_over_quota(check: PlanCheck) -> bool:
    """인터넷 보충을 켜도 하루 한도 때문에 허브에서 받지 않는 계획인가 (fetch_hub와 같은 셈: 내장·캐시에
    없는 날 × 7회가 하루에 받을 수 있는 양을 넘음). 이때는 보충을 끈 것과 같아, 계획 확인에서 미리 막습니다.
    전에는 «분석할 수 없습니다»라고 알리면서 단추는 눌려, 받기 화면에 가서야 막혔음 (2026-11-13)."""
    rng = check.fetch_range
    missing = fetch_hub(rng.start, rng.end, allow_network=False, wanted=check.wanted).days_missing
    return len(missing) * 7 > quota_stop("pop")


def _day_list(days: list[date], shown: int = 5) -> str:
    text = ", ".join(str(d) for d in days[:shown])
    return f"{text} 외 {len(days) - shown}일 (모두 {len(days)}일)" if len(days) > shown else text


def _blank_cell(d: date, name: str = "pop") -> bool:
    """허브가 표를 보냈지만 검사에 걸려 뺀 날.

    내장 묶음의 rejected이거나, 받아 둔 캐시 파일이 있는데 패널에서 빠진 날.
    """
    from oreum.data import hub

    rejected = bundle.rejected_days() if name == "pop" else bundle.rejected_days(name=name)
    return d in rejected or (hub.HUB_CACHE / name / f"{d:%Y%m%d}.csv").exists()


@dataclass
class Gaps:
    """기간 안에서 자료가 없는 칸 (2026-11-10).

    whole은 모든 지역이 없는 날(표 자체가 이상해 뺀 날 등), by_emd는 그 지역만 없는 날
    (허브 표에서 그 지역의 칸이 빠져 그 지역만 뺀 날, oreum.data.bundle.aggregate_pop_day).
    """

    whole: list[date] = field(default_factory=list)
    by_emd: dict[str, list[date]] = field(default_factory=dict)

    def emd_in(self, start: date, end: date) -> list[str]:
        """start~end 안에 빈 날이 있는 지역."""
        return sorted(c for c, ds in self.by_emd.items() if any(start <= d <= end for d in ds))


def panel_gaps(
    panel: pd.DataFrame, start: date, end: date, wanted: Callable[[date], bool] | None = None
) -> Gaps:
    """패널에서 start~end 안의 빈 칸. 계획 확인 화면(내장 묶음)과 분석(실제 패널)이 같은 함수를 씀.

    wanted를 주면 그 함수가 참인 날만 봅니다 (받지 않기로 한 날을 빈 날로 세지 않게, PlanCheck.wanted).
    """
    if start > end or panel.empty:
        return Gaps()
    days = [d for d in pd.date_range(start, end, freq="D").date if wanted is None or wanted(d)]
    seen = set(pd.to_datetime(panel["date"]).dt.date)
    have = pd.to_datetime(panel["date"]).dt.date.groupby(panel["emd_cd"]).agg(set)
    by_emd = {}
    for code in refs.emd()["emd_cd"]:
        h = have.get(code, set())
        if lack := [d for d in days if d in seen and d not in h]:
            by_emd[code] = lack
    return Gaps(whole=[d for d in days if d not in seen], by_emd=by_emd)


def _emd_names(codes) -> str:
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    return ", ".join(names[c] for c in codes)


def gap_notes(
    plan: PlanDraft, gaps: Gaps, *, island_out: list[str] = (), hole_note: bool = True
) -> list[str]:
    """빈 칸 → 한계로 알릴 안내. 판정에 관계된 지역만 알림 (대상 지역, 제주 전체에서 뺀 지역).

    빈 칸을 0이나 추정값으로 채우지 않고, 효과 엔진은 남은 날로 계산합니다 (기간을 빈칸으로 채운 뒤
    평균에서 빠짐, 2026-11-10 실측). 비교 지역은 고른 뒤에야 알 수 있어 gap_compare_notes가 따로 알림.
    허브가 통째로 내주지 않는 구간(bundle.holes)은 날짜를 늘어놓지 않고 한 줄로 알립니다. 계획 확인 화면은
    계획 점검(DATA_HOLE)이 이미 알리므로 hole_note=False로 그 줄을 뺍니다.
    """
    notes = []
    name = hub_name(plan.metric_id)
    whole = list(gaps.whole)
    for lo, hi in bundle.holes(name=name):
        if inside := [d for d in whole if lo <= d <= hi]:
            whole = [d for d in whole if d not in inside]
            if hole_note:
                notes.append(msg.DAYS_HUB_HOLE.format(start=inside[0], end=inside[-1], n=len(inside)))
    if whole:
        blank = [d for d in whole if _blank_cell(d, name)]
        other = [d for d in whole if d not in blank]
        if blank:
            notes.append(msg.DAYS_BLANK_CELL.format(days=_day_list(blank)))
        if other:
            notes.append(msg.DAYS_NO_DATA.format(days=_day_list(other)))
    for code in dict.fromkeys(t.emd_cd for t in plan.targets):
        if code in gaps.by_emd:
            notes.append(msg.EMD_BLANK_CELL.format(emd=_emd_names([code]), days=_day_list(gaps.by_emd[code])))
    if plan.kind in EFFECT_KINDS:
        hit = set()
        for t in plan.targets:
            hit |= {d for d in [*gaps.whole, *gaps.by_emd.get(t.emd_cd, [])] if t.start <= d <= t.end}
        if hit := sorted(hit):
            notes.append(msg.DAYS_IN_EVENT.format(days=_day_list(hit)))
    if island_out:
        notes.append(
            msg.EMD_ISLAND_OUT.format(emds=_emd_names(island_out), n=len(refs.emd()) - len(island_out))
        )
    return notes


def gap_compare_notes(gaps: Gaps, compare: list[str]) -> list[str]:
    """실제로 비교에 쓰인 지역의 빈 날 (그 지역만 그날 비교 평균에서 빠짐)."""
    return [
        msg.EMD_COMPARE_BLANK.format(emd=_emd_names([c]), days=_day_list(gaps.by_emd[c]))
        for c in compare
        if c in gaps.by_emd
    ]


def hub_dropped(plan: PlanDraft, check: PlanCheck) -> list[str]:
    """계획 확인 화면용: 내장 기간 안의 빈 칸을 분석 전에 미리 알림 (분석과 같은 panel_gaps·gap_notes)."""
    if get_spec(plan.dataset_ids[0]).source != "hub":
        return []
    if any(p.code == "DATA_HOLE" and p.severity == "error" for p in check.problems):
        return []  # 보는 기간이 통째로 빈 구간: 계획 점검이 이미 막았으니 «뺀 날» 안내는 군더더기
    cov = _coverage(hub_name(plan.metric_id))
    if cov is None:
        return []
    lo, hi = max(check.fetch_range.start, cov[0]), min(check.fetch_range.end, cov[1])
    if lo > hi:
        return []
    gaps = panel_gaps(bundle.load_pop(plan.metric_id, lo, hi), lo, hi, check.wanted)
    island_out = sorted(gaps.by_emd) if plan.kind == "islandwide" else []
    return gap_notes(plan, gaps, island_out=island_out, hole_note=False)


def hub_center_alt(plan: PlanDraft, check: PlanCheck) -> list[str]:
    """허브 계획이 내장 기간 밖일 때, 같은 지표로 그 기간을 덮는 센터 데이터.
    oreum.plan.check.center_alternatives."""
    if not any(get_spec(d).source == "hub" for d in plan.dataset_ids):
        return []
    rng = check.fetch_range
    return center_alternatives(plan.metric_id, rng.start, rng.end, date.today(), plan.period)


def hub_center_text(alt: list[str]) -> str:
    return HUB_GAP_CENTER.format(name=series_name(get_spec(alt[0]))) if alt else ""


def offline_check(rules: Rules, network: bool = False) -> Callable[[PlanDraft, PlanCheck], PlanCheck]:
    """내장 데이터만 쓸 때 계획 루프의 plan_check 뒤에 붙이는 점검 (HUB_OFFLINE, error).

    인터넷 보충이 꺼져 있을 때와, 켜져 있어도(network=True) 허브에서 보충하지 않는 데이터(fetchable이
    거짓: 중국인 방문인구)일 때 봅니다. 뒤의 경우에는 «보충을 켜라»는 안내를 하지 않습니다.

    전에는 이 판단(hub_gap)을 계획 확인 화면에서야 해서, AI가 내장 데이터로 분석할 수 없는 계획을
    그대로 제출하고 사용자는 대화를 마친 뒤에야 빨간 막힘을 봤음. 실제 내장 기간으로 골든셋을 돌리니
    바로 제출해야 할 20문항 중 7문항이 이렇게 막혔음 (2026-11-07). 이제 AI가 점검에서 보고 묻습니다.
    """

    def check_offline(draft: PlanDraft, check: PlanCheck) -> PlanCheck:
        can_fetch = fetchable(draft.metric_id)
        if network and can_fetch:
            return check
        block, _ = hub_gap(draft, check, rules)
        if not block:
            return check
        cov = _coverage(hub_name(draft.metric_id))
        alt = hub_center_alt(draft, check)
        how = HUB_GAP_NETWORK if can_fetch else ""
        problem = Problem(
            code="HUB_OFFLINE", severity="error", field="fetch_range",
            detail=" ".join(x for x in (block, hub_center_text(alt), how) if x),
            suggest=[f"내장 데이터 기간({cov[0]}~{cov[1]}) 안의 날짜로 바꿀지 사용자에게 묻기" if cov else "",
                     *(f"같은 지표의 센터 데이터 {a}(CSV를 받아 분석)로 바꿀지 사용자에게 묻기" for a in alt),
                     *(["설정에서 «인터넷으로 허브 데이터 보충»을 켜도록 안내"] if can_fetch else [])],
        )  # fmt: skip
        return check.model_copy(update={"ok": False, "problems": [*check.problems, problem]})

    return check_offline


def _rain_for(plan: PlanDraft, start: date, end: date):
    """일 단위 허브 계획이 강수를 쓰면 내장 기상청 ASOS 일강수. 기간을 못 덮으면 None (RAIN_MISSING)."""
    if plan.period != "D" or not plan.rain.use or plan.rain.source != "kma_asos":
        return None
    return bundle.load_rain(start, end)


def _short_start(plan: PlanDraft, rules: Rules, cov: tuple[date, date] | None) -> date | None:
    """내장 데이터가 계획의 조회 시작보다 늦게 시작하지만 판정에 꼭 필요한 기간은 덮으면 그 시작일.

    꼭 필요한 기간: 효과 판정은 사건 전 비교 지역 고르기·사전 추세 기간(일 단위 182일),
    현황은 조회 기간 자체(전년 대비만 빠짐). 그 밖(도 전체 이례성 등)은 None.
    """
    if cov is None or plan.period != "D":
        return None
    if plan.kind in EFFECT_KINDS:
        first = min(t.start for t in plan.targets)
        need = first - timedelta(days=pre_event_days(rules))
    elif plan.kind == "status":
        need = plan.fetch_range.start
    else:
        return None
    last = max(t.end for t in plan.targets) if plan.targets else plan.fetch_range.end
    return cov[0] if cov[0] <= need and last <= cov[1] else None


def analyze(
    plan: PlanDraft,
    check: PlanCheck,
    rules: Rules,
    *,
    synthetic: bool = False,
    manifest: IngestManifest | None = None,
    allow_network: bool = False,
) -> Analysis:
    """판정·현황·이례성 계산. 효과를 계산할 수 없어도 현황은 냅니다 (빈손 없음)."""
    ds = get_spec(plan.dataset_ids[0])
    timings: dict[str, float] = {}
    clock = _Clock(timings)
    with clock("load"):
        panel, rain = load_panel(
            plan, check, rules, synthetic=synthetic, manifest=manifest, allow_network=allow_network
        )
    from_files = not synthetic and bool(panel["synthetic"].all())  # 미리 보기가 아니라 가상 CSV를 읽음
    synthetic = synthetic or from_files
    dates = pd.to_datetime(panel["date"])
    out = Analysis(
        plan=plan,
        check=check,
        synthetic=synthetic,
        synthetic_csv=from_files,
        grade=ds.grade,
        dataset_name=series_name(ds),
        data_start=dates.min().date(),
        data_end=dates.max().date(),
        manifest=manifest,
        timings=timings,
    )
    codes = _codes(plan)
    if not plan.targets:
        # 제주 전체: 자료에 있는 지역만 더함. 전에는 43곳을 모두 찾다가, 41곳뿐인 법정동 데이터(카드·포스)와
        # 제주시만 있는 데이터에서 KeyError로 멈춰 «예상하지 못한 문제»만 보였음 (2026-11-16 21종 전수 검사)
        have = set(panel["emd_cd"])
        absent = [c for c in codes if c not in have]
        codes = [c for c in codes if c in have]
        only_bjd = ds.region_level == "bjd" and set(absent) <= {refs.emd_code(n) for n in BJD_MERGED}
        if absent and not only_bjd:  # 정방동·천지동만 빠진 것은 아래 법정동 안내가 이미 말함
            out.notes.append(msg.ISLAND_ABSENT.format(n=len(absent), emds=_emd_names(absent), m=len(codes)))
    if panel.attrs.get("hub_note"):
        out.notes.append(panel.attrs["hub_note"])
    if "read" in panel.attrs:  # 센터 CSV를 읽으며 고치거나 뺀 행 (docs/센터_CSV_시험.md)
        out.notes += read_notes(panel.attrs["read"], panel.attrs.get("unmapped", 0),
                                metric_label(ds.id, plan.metric_id))  # fmt: skip
    elif panel.attrs.get("unmapped"):
        out.notes.append(f"행정동을 찾지 못한 행 {panel.attrs['unmapped']:,}개는 뺐습니다")
    for f in plan.filters:
        ko = next((c.ko for c in ds.columns if c.en == f.column), f.column)
        out.notes.append(
            f"{ko}에 «{f.contains}» 글자가 든 행만 셌습니다 (재방문 코드에는 이 조건이 담기지 않습니다)"
        )
    gaps = Gaps()
    if ds.source == "hub" and not synthetic:  # 기간 안의 빈 칸 (채우지 않고 알림)
        lo, hi = max(check.fetch_range.start, out.data_start), min(check.fetch_range.end, out.data_end)
        gaps = panel_gaps(panel, lo, hi, check.wanted)
        island_out = sorted(gaps.by_emd) if plan.kind == "islandwide" else []
        if island_out:  # 한 지역의 빈 날 때문에 도 전체가 사라지지 않게: 그 지역을 올해·예년 모두에서 뺌
            panel = panel[~panel["emd_cd"].isin(island_out)].reset_index(drop=True)
            codes = [c for c in codes if c not in island_out]
        out.notes += gap_notes(plan, gaps, island_out=island_out)
    if ds.region_level == "bjd":
        out.notes.append(
            "법정동 단위 데이터라 정방동·천지동은 따로 셀 수 없습니다 (서귀동이 네 동에 걸쳐 있음)"
        )
    if plan.kind in EFFECT_KINDS:
        out.event = (min(t.start for t in plan.targets), max(t.end for t in plan.targets))
    if plan.kind in EFFECT_KINDS:
        try:
            if plan.kind == "staggered":
                cohorts = [Event((t.emd_cd,), t.start, t.end, plan.direction) for t in plan.targets]
                with clock("effect"):
                    out.effect = estimate_staggered(panel, cohorts, rules, rain)
            else:
                t0 = plan.targets[0]
                ev = Event(tuple(codes), t0.start, t0.end, plan.direction)
                with clock("effect"):
                    out.effect = falsify(panel, estimate_effect(panel, ev, rules), rules, rain)
                if plan.period == "D":  # 비교 지역 하나씩 빼기·사건 기간 하루씩 바꾸기 (판정 규칙은 그대로)
                    with clock("robust"):
                        out.robust = robustness(panel, ev, out.effect, rules, rain)
                    out.event_path = _event_path(panel, ev, out.effect, rules)
        except EffectInputError as e:
            out.errors.append(str(e))
    start, end = status_range(plan, check)
    with clock("status"):
        try:
            out.status = compute_status(panel, codes, start, end, partial=plan.kind == "status")
        except NoPeriodData:
            # 전에는 «예상하지 못한 문제»로만 보였음: 필요한 달이 하나도 없는 폴더, 전년 파일만 받은 폴더
            # (2026-11-11 A4를 화면에서 확인하다 발견)
            raise NotReady("NO_PERIOD_DATA", msg.NO_PERIOD_DATA.format(start=start, end=end)) from None
        if out.effect is not None and out.effect.comparison:
            compare = [c.emd_cd for c in out.effect.comparison]
            out.compare_index = compute_status(panel, compare, start, end).index_series
            out.notes += gap_compare_notes(gaps, compare)
        if plan.kind == "status" and len(out.status.index_series) < FEW_POINTS:
            # 계획이 받는 기간(전년 같은 기간부터)만: 폴더에 더 오래된 달이 있어도 그림은 늘 같은 길이
            wide = compute_status(panel, codes, check.fetch_range.start, end).index_series
            if len(wide) > len(out.status.index_series):  # 앞 자료가 있을 때만 (전년 대비용으로 받은 것)
                out.wide_index, out.view = wide, (start, end)
        if out.status.total_growth_pct is None:  # 전년 대비를 못 낸 까닭이 빈 날이면 그 지역을 적어 둠
            back = [
                (pd.Timestamp(d) - pd.DateOffset(years=1)).date() for d in (start, end)
            ]  # status와 같은 셈
            hit = set(gaps.emd_in(start, end)) | set(gaps.emd_in(*back))
            out.no_yoy_gap = [refs.emd().set_index("emd_cd").loc[c, "emd_nm"] for c in codes if c in hit]
        if plan.kind == "status" and len(each := list(dict.fromkeys(codes))) > 1:
            wide_from = check.fetch_range.start if out.wide_index else None
            out.regions = _region_status(panel, each, start, end, gaps, wide_from)
        if plan.kind == "status":
            out.facts = status_facts(out.status, plan.period, start, end)
            out.region_facts = [status_facts(r.status, plan.period, start, end) for r in out.regions]
        rank = out.status.rank or next((r.status.rank for r in out.regions if r.status.rank), None)
        if rank is not None and (left_out := [c for c in gaps.emd_in(start, end) if c not in codes]):
            out.notes.append(msg.RANK_OUT.format(n=rank.of, emds=_emd_names(left_out)))
        if plan.kind == "islandwide":
            out.anomaly = compute_anomaly(panel, start, end, rules)
    return out


def _region_status(
    panel: pd.DataFrame, codes: list[str], start: date, end: date, gaps: Gaps, wide_from: date | None
) -> list[RegionStatus]:
    """지역마다 따로 낸 현황. 계산식은 지역이 하나일 때와 같습니다 (compute_status를 지역 수만큼 부름).

    빈 날 때문에 전년 대비를 못 낸 지역은 그 지역만 표시합니다 (no_yoy_gap). wide_from을 주면 보는 기간이
    짧은 현황이라, 추이 그림에 쓸 앞 자료까지의 지수도 지역마다 냅니다 (합친 값의 wide_index와 같은 셈).
    """
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    back = [(pd.Timestamp(d) - pd.DateOffset(years=1)).date() for d in (start, end)]  # status와 같은 셈
    hit = set(gaps.emd_in(start, end)) | set(gaps.emd_in(*back))
    out = []
    for code in codes:
        status = compute_status(panel, [code], start, end, partial=True)
        wide = compute_status(panel, [code], wide_from, end).index_series if wide_from else []
        out.append(
            RegionStatus(
                emd_cd=code,
                emd_nm=names[code],
                status=status,
                no_yoy_gap=status.total_growth_pct is None and code in hit,
                wide_index=wide,
            )
        )
    return out


def no_yoy_reason(
    a: Analysis, doc: bool = False, gap: list[str] | None = None, partial: bool | None = None
) -> str:
    """전년 대비가 없는 까닭: 빈 날 / 받지 못한 달 / 효과 판정이라 조회 기간 전체의 전년을 읽지 않음 /
    센터 파일에 전년 없음 / 내장 데이터에 전년 없음.

    화면(현황 카드·한계)과 보고서(한계)가 같은 말을 씁니다. 전에는 화면에만 나와 보고서에서는 말없이 빠졌음.
    doc=True는 보고서 문서용 (합니다체). 화면은 해요체.

    효과 판정의 전년 대비는 사건 앞 비교 기간까지 포함한 조회 기간 전체(status_range)로 내는데, 읽는 자료가
    그 조회 기간뿐이라 전년은 늘 없습니다. 전에는 이때 «내장 데이터에 전년 같은 기간이 없어»라고 해,
    내장 데이터에 전년 같은 달이 있는 사건에서 사실과 달랐음 (2026-11-16).

    gap: 지역이 여럿인 현황에서 한 지역의 까닭을 물을 때, 빈 날이 있는 지역 이름 (없으면 빈 목록).
    주지 않으면 지금처럼 지역을 더한 값의 까닭 (a.no_yoy_gap).
    """
    gap = a.no_yoy_gap if gap is None else gap
    if gap:
        text = msg.STATUS_NO_YOY_GAP_DOC if doc else msg.STATUS_NO_YOY_GAP
        return text.format(emds=", ".join(gap))
    m = a.manifest
    if m is not None and m.missing:
        text = msg.STATUS_NO_YOY_MISSING_DOC if doc else msg.STATUS_NO_YOY_MISSING
        return text.format(months=", ".join(months_text(m.missing)))
    if a.plan.kind in EFFECT_KINDS:
        start, end = status_range(a.plan, a.check)
        text = msg.STATUS_NO_YOY_EFFECT_DOC if doc else msg.STATUS_NO_YOY_EFFECT
        return text.format(start=start, end=end)
    if partial is None:
        partial = a.status is not None and a.status.partial_growth is not None
    if partial:  # 기간 전체는 못 냈지만 남은 달끼리 비교한 값은 냄 (2026-11-17)
        return msg.STATUS_NO_YOY_PARTIAL_DOC if doc else msg.STATUS_NO_YOY_PARTIAL
    if get_spec(a.plan.dataset_ids[0]).source == "center":
        return msg.STATUS_NO_YOY_CENTER_DOC if doc else msg.STATUS_NO_YOY_CENTER
    return msg.STATUS_NO_YOY_DOC if doc else msg.STATUS_NO_YOY


def region_no_yoy(a: Analysis, r: RegionStatus, doc: bool = False) -> str:
    """지역이 여럿인 현황에서 한 지역의 전년 대비가 없는 까닭 (그 지역의 빈 날이면 그 지역 이름으로)."""
    part = r.status.partial_growth is not None
    return no_yoy_reason(a, doc, gap=[r.emd_nm] if r.no_yoy_gap else [], partial=part)


def limit_lines(a: Analysis, doc: bool = False) -> list[str]:
    """«한계» 구획의 줄 (화면·보고서 공통): 데이터의 한계, 분석하며 남긴 안내, 전년 대비를 못 낸 까닭.

    화면과 보고서가 같은 목록을 써야 한계 구획이 있는지(구획 번호)가 서로 같습니다. 비면 한계 구획이 없습니다.
    doc=True는 보고서 문서용 (합니다체).
    """
    st = a.status
    no_yoy = [no_yoy_reason(a, doc)] if st is not None and st.total_growth_pct is None else []
    if not no_yoy:  # 더한 값은 나왔는데 전년 대비가 없는 지역이 있을 때 (지역이 여럿인 현황)
        no_yoy = [region_no_yoy(a, r, doc) for r in a.regions if r.status.total_growth_pct is None]
    lines = [*limits_for(a.plan.dataset_ids[0], a.plan.kind), *a.notes, *no_yoy]
    return list(dict.fromkeys(lines))


def revisit_plan(plan: PlanDraft, rules: Rules, bundle_choice: Bundle = "A") -> RevisitPlan:
    """계획 → 재방문 코드 내용. 효과는 사건 길이(일·개월), 현황·도 전체는 조회 기간의 개월 수."""
    if plan.kind in EFFECT_KINDS:
        t0 = min(plan.targets, key=lambda t: t.start)
        start = t0.start
        length = (t0.end - t0.start).days + 1 if plan.period == "D" else _months(t0.start, t0.end)
    else:
        start, length = plan.fetch_range.start, _months(plan.fetch_range.start, plan.fetch_range.end)
    stagger = tuple((t.start - start).days for t in plan.targets[1:]) if plan.kind == "staggered" else ()
    return RevisitPlan(
        kind=plan.kind,
        dataset_id=plan.dataset_ids[0],
        metric_id=plan.metric_id,
        targets=tuple(t.emd_cd for t in plan.targets),
        start=start,
        length=length,
        rules_version=rules.version,
        seed=rules.seed,
        stagger_days=stagger,
        direction=plan.direction,
        rain=plan.rain.use,
        bundle=bundle_choice,
        commercial=plan.commercial,
    )


def robust_text(a: Analysis) -> str:
    """민감도 한 줄 (화면 카드 제목 아래·보고서). 견줄 것이 없으면 빈 문자열."""
    if a.effect is None or not a.robust:
        return ""
    from oreum.report.render import VERDICT_KO

    same, n = agreement(a.effect, a.robust)
    if n == 0:
        return ""
    if same == n:
        tail = "판정이 흔들리지 않습니다."
    elif same >= 0.75 * n:
        tail = "판정이 대체로 유지됩니다."
    else:
        tail = "조건에 따라 판정이 달라지니 결과를 조심해서 읽어 주세요."
    return (
        f"비교 지역을 하나씩 빼거나 사건 기간을 하루씩 바꿔 {n}가지로 다시 판정해 보니 "
        f"{same}가지에서 같은 판정({VERDICT_KO[a.effect.verdict]})이 나왔습니다. {tail}"
    )


PATH_AFTER_DAYS = 14  # 화면 추이 그림: 사건이 끝난 뒤 며칠까지 그리나


def _event_path(panel, ev: Event, effect: EffectResult, rules: Rules):
    """화면 추이 그림에 쓸 실제 사건의 경로 (사건 직전 기준 기간 ~ 사건 뒤 2주). 못 그리면 None."""
    if effect.effect_pct is None or not effect.comparison:
        return None
    try:
        path = event_path(panel, ev, [c.emd_cd for c in effect.comparison], rules)
    except EffectInputError:
        return None
    path = path[path.index <= pd.Timestamp(ev.end) + pd.Timedelta(days=PATH_AFTER_DAYS)].dropna()
    rows = zip(path.index, path["target"], path["compare"], path["gap"], strict=True)
    return [(d.date(), float(t), float(c), float(g)) for d, t, c, g in rows] or None


def plan_summary(plan: PlanDraft) -> str:
    """무엇을·어디서·언제 한 줄 (보고서 첫머리)."""
    ds = get_spec(plan.dataset_ids[0])
    where = ", ".join(f"{t.emd_nm} {t.start}~{t.end}" for t in plan.targets) or (
        f"제주 전체 {plan.fetch_range.start}~{plan.fetch_range.end}"
    )
    return f"{where} · {series_name(ds)} {metric_label(ds.id, plan.metric_id)}"


def target_line(plan: PlanDraft) -> str:
    """«한눈에 보기»의 대상 줄: «대정읍, 읍면동 단위 내국인 유동인구 방문인구, 사건 기간 2024-11-28 ~ …».

    화면과 보고서가 같은 줄을 씁니다. 전에는 보고서만 plan_summary의 «대정읍 2024-11-28~2024-12-01 · …»
    꼴이었음 (2026-11-16).
    """
    spans = {(t.start, t.end) for t in plan.targets}
    if len(spans) == 1:
        start, end = next(iter(spans))
        when = f"{start} ~ {end}"
    elif spans:
        when = ", ".join(f"{t.emd_nm} {t.start} ~ {t.end}" for t in plan.targets)
    else:
        when = f"{plan.fetch_range.start} ~ {plan.fetch_range.end}"
    where = ", ".join(dict.fromkeys(t.emd_nm for t in plan.targets)) or msg.FORM_ISLAND
    ds = get_spec(plan.dataset_ids[0])
    what = f"{series_name(ds)} {metric_label(ds.id, plan.metric_id)}"
    label = msg.CARD_PLAN_WHEN_EFFECT if plan.kind in EFFECT_KINDS else msg.CARD_PLAN_WHEN_STATUS
    return msg.ASKED_LINE.format(where=where, what=what, label=label, when=when)


def _months(a: date, b: date) -> int:
    return (pd.Period(b, "M") - pd.Period(a, "M")).n + 1


def finish(
    analysis: Analysis,
    rules: Rules,
    *,
    bundle_choice: Bundle = "A",
    llm_calls: list[LlmCall] | None = None,
    runs_dir: Path | None = None,
    run_id: str | None = None,
    add_level_figure: bool = False,
    client=None,
    timings: dict[str, float] | None = None,
    ai_steps: list[str] | None = None,
) -> tuple[RenderResult, str]:
    """보고서를 쓰고(반출 점검을 통과할 때만) 실행 기록 run.json을 남깁니다.

    timings: 화면이 잰 단계 시간 (예: 계획 세우기 «plan»). 분석·보고서 단계 시간과 합쳐 run.json에 남깁니다.
    ai_steps: AI가 계획을 세우며 한 일의 목록 (화면이 넘김). 보고서의 출처 구획에 한 줄로 적습니다.
    돌려주는 값: (보고서 결과, 재방문 코드).
    """
    timings = {**(timings or {}), **analysis.timings}
    clock = _Clock(timings)
    runs_dir = runs_dir or RUNS_DIR  # 부를 때 읽음 (시험이 RUNS_DIR을 바꾸면 실제 runs에 쓰지 않게)
    run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    code = encode(revisit_plan(analysis.plan, rules, bundle_choice))
    inp = ReportInput(
        run_id=run_id,
        question=analysis.plan.question,
        grade=analysis.grade,
        dataset_name=analysis.dataset_name,
        data_start=analysis.data_start,
        data_end=analysis.data_end,
        revisit_code=code,
        bundle=bundle_choice,
        synthetic=analysis.synthetic,
        effect=analysis.effect,
        status=analysis.status,
        regions=analysis.regions,
        anomaly=analysis.anomaly,
        event=analysis.event,
        add_level_figure=add_level_figure,
        compare_index=analysis.compare_index,
        event_path=analysis.event_path,
        metric_name=metric_label(analysis.plan.dataset_ids[0], analysis.plan.metric_id),
        wide_index=analysis.wide_index,
        view=analysis.view,
        summary=target_line(analysis.plan),
        robust_line=robust_text(analysis),
        limits=limit_lines(analysis, doc=True),
        kind=analysis.plan.kind,
        errors=analysis.errors,
        facts=analysis.facts,
        region_facts=analysis.region_facts,
        unit=unit_of(analysis.plan.metric_id),
        sum_ok=has_total(analysis.plan.metric_id),
        focus=analysis.plan.focus,
        ai_work=msg.AI_WORK_DOC.format(steps=msg.AI_WORK_SEP.join(ai_steps)) if ai_steps else "",
    )
    # 실제로 분석한 대상 줄도 함께: 되묻기에서 주제가 바뀌면 질문과 대상이 다름 (2026-11-16)
    payload = build_payload(
        mask_numbers(analysis.plan.question), analysis.effect, analysis.status, analysis.anomaly,
        regions=analysis.regions,
        target=inp.summary,
        # 현황에서 더 읽어 낸 값: 센터 데이터(R등급)는 수준 값·배수를 만들 때부터 뺌 (달 이름과 많고 적음만)
        facts=llm_facts(analysis.facts, inp.unit, shows_levels(analysis.grade), inp.sum_ok),
        region_facts=[
            llm_facts(f, inp.unit, shows_levels(analysis.grade), inp.sum_ok) for f in analysis.region_facts
        ],
        focus=analysis.plan.focus if analysis.plan.kind == "status" else None,
    )  # fmt: skip
    with clock("explain"):
        inp.explanation = explain(client, rules, payload, template_explanation(inp))
    llm_calls = [*(llm_calls or []), *inp.explanation.llm_calls]
    with clock("render"):
        result = render_report(inp, rules, runs_dir)
    result.explanation = inp.explanation
    if result.written:
        status = analysis.status
        regions = analysis.regions
        if status is not None and analysis.grade == "R":  # R등급 수준·지수 계열은 기록에도 남기지 않음 (G2)
            bare = {"level_series": [], "index_series": []}
            status = status.model_copy(update=bare)
            regions = [r.model_copy(update={"status": r.status.model_copy(update=bare)}) for r in regions]
        record = RunRecord(
            run_id=run_id,
            created_at=datetime.now(),
            app_version=__version__,
            rules_version=rules.version,
            rules_hash=rules.hash,
            spec_dict_hash=spec_hash(),
            revisit_code=code,
            plan=AnalysisPlan(
                **analysis.plan.model_dump(),
                plan_id=run_id,
                expected=analysis.check.expected,
                locked=True,
                rules_version=rules.version,
            ),
            downloads=download_table(analysis.plan, analysis.check, analysis.manifest),
            ingest=analysis.manifest,
            effect=analysis.effect,
            status=status,
            status_by_region=regions,
            anomaly=analysis.anomaly,
            gate=result.gate,
            llm_calls=llm_calls or [],
            timings=timings,
            errors=analysis.errors,
        )
        path = runs_dir / run_id / "run.json"
        dumped = record.model_dump(mode="json")
        if not regions:  # 지역이 하나인 현황·효과·제주 전체의 기록은 예전과 글자까지 같게
            del dumped["status_by_region"]
        if dumped["plan"].get("focus") == "trend":  # 초점을 고르지 않은 계획의 기록도 예전과 같게
            del dumped["plan"]["focus"]
        path.write_text(
            json.dumps(dumped, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        result.files.append(path)
    return result, code


def draft_from_revisit(rp: RevisitPlan, question: str = "(재방문 코드로 불러온 계획)") -> PlanDraft:
    """재방문 코드 → 계획 초안 (revisit_plan의 반대). 질문 문장은 코드에 없으므로 자리 표시 문구를 씁니다."""
    ds = get_spec(rp.dataset_id)
    names = refs.emd().set_index("emd_cd")["emd_nm"]

    def span(start: date) -> tuple[date, date]:
        if rp.kind in EFFECT_KINDS and ds.period == "D":
            return start, start + timedelta(days=rp.length - 1)
        last = pd.Period(start, "M") + (rp.length - 1)
        return start, last.end_time.date()

    starts = [rp.start, *(rp.start + timedelta(days=d) for d in rp.stagger_days)]
    if len(starts) < len(rp.targets):
        starts += [rp.start] * (len(rp.targets) - len(starts))
    targets = [
        {"emd_cd": c, "emd_nm": names[c], "start": s.isoformat(), "end": span(s)[1].isoformat()}
        for c, s in zip(rp.targets, starts, strict=False)
    ]
    first, last = span(rp.start)
    if targets:
        first = min(date.fromisoformat(t["start"]) for t in targets)
        last = max(date.fromisoformat(t["end"]) for t in targets)
    return PlanDraft.model_validate({
        "question": question, "kind": rp.kind, "metric_id": rp.metric_id, "dataset_ids": [rp.dataset_id],
        "targets": targets, "period": ds.period, "fetch_range": {"start": first, "end": last},
        "direction": rp.direction, "commercial": rp.commercial,
        "rain": {"use": rp.rain, "source": "kma_asos" if rp.rain else "none"},
    })  # fmt: skip


@dataclass
class PastRun:
    """사이드바 «만든 보고서» 한 줄 (run.json에서 읽음, 데이터 값 없음)."""

    run_id: str
    created_at: datetime
    title: str  # 사이드바용 짧은 한 줄 «애월읍 26.01.01~06.30 · 총매출액»
    outcome: str
    plan: PlanDraft
    report: Path | None
    code: str | None = None


# 이 오름(서버)을 켠 시각. 사이드바 «만든 보고서»는 이 뒤에 만든 것만 보입니다 (2026-11-10).
# 센터 PC를 여러 사람이 쓰면 앞 사람의 질문·판정이 다음 사람 화면에 보였음. 그 전 기록은 첫 화면에서 묻습니다.
def _runs(runs_dir: Path | None) -> Path:
    """부를 때 RUNS_DIR을 읽음.
    기본값으로 묶으면 시험이 바꾼 폴더를 못 봐서 실제 runs를 읽었음 (2026-11-10)."""
    return runs_dir or RUNS_DIR


def _read_run(f: Path) -> RunRecord | None:
    try:
        return RunRecord.model_validate_json(f.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


def list_runs(
    runs_dir: Path | None = None, limit: int = 10, only: Iterable[str] | None = None
) -> list[PastRun]:
    """최근 실행 (새것부터). only를 주면 그 폴더 이름(run_id)만. 읽지 못하는 run.json은 건너뜁니다.

    앱은 화면(session)이 만든 것만 넘깁니다. 전에는 «오름을 켠 뒤 만든 것 전부»여서, 서버를 켜 둔 채
    사람이 바뀌면 앞 사람의 질문·판정·재방문 코드가 다음 사람 사이드바에 보였음 (2026-11-11).
    """
    mine = None if only is None else set(only)
    runs_dir = _runs(runs_dir)
    from oreum.report.render import VERDICT_KO

    out = []
    for f in sorted(runs_dir.glob("*/run.json"), reverse=True):
        rec = _read_run(f)
        if mine is not None and f.parent.name not in mine:
            continue
        if rec is None or rec.plan is None:
            continue
        plan = PlanDraft.model_validate(rec.plan.model_dump(include=set(PlanDraft.model_fields)))
        if rec.effect is not None:
            outcome = VERDICT_KO[rec.effect.verdict]
        elif rec.anomaly is not None:
            outcome = "이례성"
        else:
            outcome = "현황"
        doc = f.parent / "report.docx"
        names = "·".join(t.emd_nm for t in plan.targets[:2]) + (" 외" if len(plan.targets) > 2 else "")
        a, b = (
            (min(t.start for t in plan.targets), max(t.end for t in plan.targets))
            if plan.targets
            else (plan.fetch_range.start, plan.fetch_range.end)
        )
        metric = metric_label(plan.dataset_ids[0], plan.metric_id)
        title = f"{names or '제주 전체'} {a:%y.%m.%d}~{b:%m.%d} · {metric}"
        report = doc if doc.exists() else None
        out.append(PastRun(rec.run_id, rec.created_at, title, outcome, plan, report, rec.revisit_code))
        if len(out) >= limit:
            break
    return out


def other_runs(mine: Iterable[str], runs_dir: Path | None = None) -> list[Path]:
    """mine(이 화면이 만든 폴더 이름)에 없는 실행 폴더 (첫 화면 «전에 만든 보고서» 안내용).
    기록(run.json)을 못 읽는 폴더도 셉니다."""
    runs_dir = _runs(runs_dir)
    if not runs_dir.exists():
        return []
    mine = set(mine)
    return sorted(p for p in runs_dir.iterdir() if p.is_dir() and p.name not in mine)


def run_dirs(names: Iterable[str], runs_dir: Path | None = None) -> list[Path]:
    """폴더 이름(run_id) → 아직 남아 있는 실행 폴더 («이용 마치기»가 내가 만든 것을 셀 때)."""
    runs_dir = _runs(runs_dir)
    return [d for d in (runs_dir / n for n in names) if d.is_dir()]


def remove_runs(dirs: list[Path], runs_dir: Path | None = None) -> int:
    """실행 폴더 여럿을 지웁니다. 지운 파일 수 (runs 밖 경로는 건드리지 않음, remove_run)."""
    return sum(remove_run(d, runs_dir) for d in dirs)


def remove_run(run_dir: Path, runs_dir: Path | None = None) -> int:
    """실행 하나의 폴더를 지웁니다 (결과 화면 «이번 결과 지우기»). runs 밖 경로는 지우지 않습니다."""
    runs_dir = _runs(runs_dir)
    run_dir, runs_dir = run_dir.resolve(), runs_dir.resolve()
    if run_dir.parent != runs_dir or not run_dir.is_dir():
        return 0
    files = [p for p in run_dir.rglob("*") if p.is_file()]
    shutil.rmtree(run_dir)
    return len(files)


def clear_runs(runs_dir: Path | None = None) -> int:
    """실행 결과 폴더를 비웁니다 (퇴실 전 «기록 지우기»). 지운 파일 수를 돌려줍니다. 허브 캐시는 남깁니다."""
    runs_dir = _runs(runs_dir)
    if not runs_dir.exists():
        return 0
    files = [p for p in runs_dir.rglob("*") if p.is_file()]
    for p in files:
        p.unlink()
    for d in sorted((p for p in runs_dir.rglob("*") if p.is_dir()), key=lambda x: len(x.parts), reverse=True):
        d.rmdir()
    return len(files)
