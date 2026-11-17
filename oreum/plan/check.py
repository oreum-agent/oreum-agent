"""plan_check — 계획 초안을 데이터를 받기 전에 점검합니다 (도구(API) 설계 2.2).

LLM 계획 루프와 폼 모드가 똑같이 부릅니다. 돌려주는 것: 문제 목록(코드·심각도·고칠 곳·대안), 파일 수,
받을 기간, 예상 경로와 판정 상한, 허브 보충 호출 수. 상한은 «예상»이고, 데이터를 받은 뒤
estimate_effect가 경로를 확정합니다 (다르면 route_changed_from_plan).
"""

from __future__ import annotations

import difflib
from datetime import date, timedelta
from itertools import pairwise
from typing import Literal

import pandas as pd

from oreum.data import bundle, refs
from oreum.data.hub import daily_quota, dataset_name, quota_stop
from oreum.report.messages import SETTING_HUB_QUOTA
from oreum.rules import Rules
from oreum.schema.plan import DateRange, Expected, FileCount, PlanCheck, PlanDraft, Problem, months_of
from oreum.schema.spec import SpecDataset
from oreum.spec import filter_columns, get_spec, load_spec, series, series_ids, series_name, version_months

EFFECT_KINDS = {"single", "multi", "staggered"}
# 허브 API 실측 (데이터 설계 3장). 외국인 묶음(589 중국인, 589-all, 590)은 내장만 써서 0
HUB_CALLS_PER_DAY = {"hub:583": 7, "hub:589": 0, "hub:589-all": 0, "hub:590": 0, "hub:613": 64, "hub:612": 0}
HUB_ALT = "hub:583"  # 읍면동별로만 받는 센터 데이터의 대안 지표 (방문인구)
HUB_READABLE = {"hub:583", "hub:589", "hub:589-all", "hub:590"}  # 내장 묶음이 있어 오름이 읽는 허브 데이터
ROUTE_OF = {"single": "spatial", "multi": "multi", "staggered": "staggered"}
# 그곳에 사는 사람을 센 지표: 행사·사업으로 며칠 사이에 움직이는 값이 아님. 장기체류 외국인 거주인구로
# 방어축제를 판정하니 «근거 강함 +16.7%»가 나왔고, 조건을 바꾼 8가지 가운데 2가지만 같았음 (2026-11-17)
STEADY_METRICS = {"pop_resident", "pop_resident_fl"}


def _months(start: date, end: date) -> int:
    return (pd.Period(end, "M") - pd.Period(start, "M")).n + 1


def _month_start(d: date, back: int = 0) -> date:
    return (pd.Period(d, "M") - back).start_time.date()


def _month_end(d: date) -> date:
    return pd.Period(d, "M").end_time.date()


def data_end(ds: SpecDataset, today: date) -> date:
    """받을 수 있는 마지막 날. 끝난 데이터(available_to)는 그달 말일, 아니면 월 자료는 지난달까지,
    일 자료는 어제까지 (허브 실제 끝날은 수집 뒤 확인)."""
    if ds.available_to:
        return (pd.Timestamp(f"{ds.available_to}-01") + pd.offsets.MonthEnd(0)).date()
    if ds.period == "M":
        return _month_start(today) - timedelta(days=1)
    return today - timedelta(days=1)


LEVEL_KO = {"station": "정류소", "grid": "격자", "observatory": "관측소", "none": "지역 구분 없음"}


def analyzable(ds: SpecDataset) -> bool:
    """오름이 읍면동끼리 견줄 수 있는 데이터인가. 허브는 내장 유동인구(내국인·외국인)만 읽고
    (버스 등은 아직 못 읽음), 센터는 읍면동·법정동 단위만 행정동으로 합칩니다 (center_panel)."""
    if ds.source == "hub":
        return ds.id in HUB_READABLE
    return ds.region_level in ("emd", "bjd")


def _per_emd_only(ds: SpecDataset) -> bool:
    """읍면동별로만 조회되는 데이터. 데이콘 답변(2026-11-05)으로 센터 데이터는 읍면동을 고르지 않으면
    전체 읍면동이 한 파일로 받아지므로 지금은 해당 없음 (명세 사전 whole_region_one_file=True)."""
    return ds.source == "center" and ds.whole_region_one_file is not True


def _analysis_range(draft: PlanDraft) -> tuple[date, date]:
    if draft.targets:
        return min(t.start for t in draft.targets), max(t.end for t in draft.targets)
    return draft.fetch_range.start, draft.fetch_range.end


def _fetch_range(draft: PlanDraft, rules: Rules) -> DateRange:
    start, end = _analysis_range(draft)
    if draft.kind in EFFECT_KINDS:
        start = _month_start(start, rules.windows.pre_event_months_to_fetch)
        end = _month_end(end)
    elif draft.kind == "islandwide":
        start = (pd.Timestamp(start) - pd.DateOffset(years=rules.anomaly.years)).date()
    elif draft.kind == "status":  # 전년 같은 달 대비를 내려고 조회 기간 앞 12개월도 받음
        start = _month_start(start, 12)
    return DateRange(start=start, end=end)


FEW_POINTS = 4  # 현황의 점(일·월)이 이보다 적으면 추이 그림에 앞 자료까지 그림 → 그 사이도 받음


def _fetch_windows(draft: PlanDraft, rules: Rules) -> list[DateRange]:
    """받을 기간 가운데 실제로 쓰는 구간들. 비어 있으면 받을 기간 전체를 씁니다.

    - 제주 전체 이례성: 보는 기간과 직전 anomaly.years년의 같은 기간 (compute_anomaly, 전년 대비도 그 안).
      전에는 그 사이를 통째로 받으려 해 두 달을 보는 데 허브 853일(5,971회)을 받아야 했음. 쓰는 날은
      186일 (2026-11-13). 센터 CSV는 그때 고치지 않아 석 달을 보는 데 39개월치를 요구했음. 쓰는 것은
      12개월치 (2026-11-16 탐나는전).
    - 현황: 보는 달들과 전년 같은 달들 (전년 대비는 달을 다 덮어야 내므로 달 단위로 맞춤). 여섯 달을
      보는 데 18개월치를 요구했음. 쓰는 것은 12개월치. 점이 FEW_POINTS보다 적은 짧은 현황은 추이 그림이
      앞 자료까지 그리므로 그대로 다 받음.
    구간이 겹치면(1년 가까이 보면) 나눌 것이 없어 빈 목록.
    2026-11-16에 센터 21종을 돌려, 구간 밖 달을 빼도 결과가 같은 것을 확인하고 넓힘.
    """
    if draft.kind == "islandwide":
        start, end = draft.fetch_range.start, draft.fetch_range.end
        back = [pd.DateOffset(years=y) for y in range(rules.anomaly.years, -1, -1)]
        spans = [((pd.Timestamp(start) - b).date(), (pd.Timestamp(end) - b).date()) for b in back]
    elif draft.kind == "status":
        start, end = _analysis_range(draft)
        points = _months(start, end) if draft.period == "M" else (end - start).days + 1
        if points < FEW_POINTS:
            return []
        prev_end = _month_end((pd.Timestamp(end) - pd.DateOffset(years=1)).date())
        spans = [(_month_start(start, 12), prev_end), (_month_start(start), end)]
    else:
        return []
    if any(a[1] >= b[0] for a, b in pairwise(spans)):  # 1년 가까이 보면 구간이 겹침
        return []
    return [DateRange(start=a, end=b) for a, b in spans]


def _hub_calls(
    ds: SpecDataset, rng: DateRange, coverage: tuple[date, date] | None, today: date,
    windows: list[DateRange] | None = None,
) -> int:  # fmt: skip
    """내장 데이터 밖이면서 허브에 자료가 있는 날 × 하루 호출 수.

    자료 기간 밖 날짜는 받을 수 없으니 세지 않습니다. windows가 있으면 그 구간 안의 날만 셉니다.
    """
    first = date.fromisoformat(f"{ds.available_from}-01") if ds.available_from else rng.start
    lo, hi = max(rng.start, first), min(rng.end, data_end(ds, today))
    if lo > hi:
        return 0
    days = pd.date_range(lo, hi, freq="D")
    if coverage:
        days = days[(days < pd.Timestamp(coverage[0])) | (days > pd.Timestamp(coverage[1]))]
    if windows:
        days = [d for d in days if any(pd.Timestamp(w.start) <= d <= pd.Timestamp(w.end) for w in windows)]
    return len(days) * HUB_CALLS_PER_DAY.get(ds.id, 0)


SHORT_EVENT_SHARE = 0.5  # 사건 일수가 묶이는 달 일수의 이 비율보다 적으면 «효과가 묻힐 수 있음» 주의


def _holes(datasets: list[SpecDataset], draft: PlanDraft, rng: DateRange, windows, add) -> None:
    """허브가 통째로 내주지 않는 구간(bundle.holes, 중국인 방문인구 2025-04-01~05-31)에 걸린 계획.

    보는 기간이 모두 그 안이면 분석할 자료가 없어 막고, 일부만 걸리거나 견줄 앞 기간이 걸리면 알립니다.
    엔진은 빈 날을 빼고 계산합니다: 효과 판정은 되고, 그 달의 전년 대비·예년 비교만 빠짐 (2026-11-16 실측).
    """
    a_start, a_end = _analysis_range(draft)
    why = "허브가 자료를 내주지 않아(허브 쪽 오류)"
    for d in datasets:
        name = dataset_name(d.id) if d.source == "hub" else None
        for lo, hi in bundle.holes(name=name) if name else []:
            span = f"{lo} ~ {hi}"
            before = pd.date_range(max(lo, rng.start), min(hi, rng.end), freq="D")
            if lo <= a_start and a_end <= hi:
                detail = f"{span}은 {why} 분석할 수 없습니다. 그 밖의 기간으로 바꿔 주세요"
                add("DATA_HOLE", "error", "targets", detail)
            elif a_start <= hi and lo <= a_end:
                detail = f"{span}은 {why} 보는 기간 가운데 그 날들은 빼고 계산합니다"
                add("DATA_HOLE", "warn", "targets", detail)
            elif any(not windows or any(w.start <= x.date() <= w.end for w in windows) for x in before):
                if draft.kind in EFFECT_KINDS:
                    detail = f"사건 전 비교 기간 가운데 {span}은 {why} 빼고, 남은 날로 판정합니다"
                else:
                    detail = f"전년 같은 기간 가운데 {span}은 {why} 전년 대비·예년 비교에서 빠집니다"
                add("DATA_HOLE", "warn", "fetch_range", detail)


def center_alternatives(metric_id: str, start: date, end: date, today: date, period: str = "D") -> list[str]:
    """그 기간을 덮는, 같은 지표의 센터 데이터 계열 (판은 한 계열, 계열마다 가장 새 판 id 하나).
    내장 허브(내국인)와 같은 뜻이 되게 외국인 데이터는 뺍니다. 명세에서 찾습니다.
    쓰는 곳: 달 단위 주의의 일 단위 대안, 인터넷 보충이 꺼졌을 때 허브 대신 센터 CSV (2026-11-09:
    2025년 방어축제를 인터넷 보충 켜기로만 안내하고 센터 유동인구 CSV는 말하지 않았음)."""
    out: list[str] = []
    for d in load_spec():
        if not (d.source == "center" and d.period == period and metric_id in d.metrics
                and "외국인" not in d.name_ko and analyzable(d)):  # fmt: skip
            continue
        members = series(d.id)
        if members[-1].id in out:
            continue
        starts = [m.available_from for m in members if m.available_from]
        last = max(data_end(m, today) for m in members)
        if starts and date.fromisoformat(f"{min(starts)}-01") <= start and end <= last:
            out.append(members[-1].id)
    return out


def _daily_visit(start: date, end: date, specs: dict, coverage, today: date) -> list[str]:
    """그 기간을 일 단위로 볼 수 있는 내국인 방문인구 데이터 (내장 허브를 먼저)."""
    hub = [HUB_ALT] if coverage and coverage[0] <= start and end <= coverage[1] else []
    return hub + center_alternatives("pop_visit", start, end, today)


def _monthly(draft: PlanDraft, effect: bool, specs: dict, coverage, today: date, add) -> None:
    """월 단위 데이터에 날짜(일)로 정한 기간: 달로 묶임을 알리고, 짧은 사건이면 효과가 묻힐 수 있음을 알림.
    예전엔 화면만 «달로 묶어 봅니다»를 띄워 AI는 몰랐고, 4일 축제가 두 달 합계에 묻힌다는 말도 없었음
    (2026-11-09)."""
    a, b = min(t.start for t in draft.targets), max(t.end for t in draft.targets)
    if a == _month_start(a) and b == _month_end(b):
        return
    span = f"{a.year}년 {a.month}월 ~ {b.year}년 {b.month}월"
    short = [
        ((t.end - t.start).days + 1, (_month_end(t.end) - _month_start(t.start)).days + 1)
        for t in draft.targets
        if (t.end - t.start).days + 1
        < SHORT_EVENT_SHARE * ((_month_end(t.end) - _month_start(t.start)).days + 1)
    ]
    if effect and short:
        days, whole = short[0]
        alt = _daily_visit(a, b, specs, coverage, today)
        tail = " 사건 기간만 보려면 일 단위인 방문인구로 바꿔 보세요" if alt else ""
        add("MONTHLY_SHORT_EVENT", "warn", "targets",
            f"월 단위 데이터라 {span} 전체로 봅니다. 사건 {days}일이 {whole}일 합계에 섞여 효과가 작게 "
            f"보일 수 있습니다.{tail}", alt)  # fmt: skip
    else:
        add("MONTHLY_ROUNDED", "warn", "targets", f"월 단위 데이터라 날짜는 달로 묶어 {span} 전체로 봅니다")


def biz_matches(column: str, word: str) -> list[str] | None:
    """업종 표(data/ref/pos_biz.csv)에서 그 칸의 이름 가운데 word가 든 것 (표 순서, 겹침 없이).
    업종 표가 없는 칸(카드의 biz_nm, 메뉴 칸 등)이면 None. 계획 점검과 계획 확인 화면이 함께 씁니다."""
    table = refs.pos_biz()
    if column not in table.columns or not column.endswith("_nm"):
        return None
    return [n for n in dict.fromkeys(table[column]) if word in n]


def _filter_word(column: str, word: str, dims: dict[str, str]) -> tuple[str, list[str]] | None:
    """업종 거르기 말이 업종 표의 이름과 맞지 않으면 (알릴 글, 고칠 방법). 맞거나 표가 없는 칸이면 None.

    전에는 거르는 «칸»만 확인해, AI가 «카페»를 중분류·소분류로, «치킨»을 중분류로 거르는 계획을 냈음.
    업종 표에 «카페»가 든 이름은 «빠/카페»(유흥주점)·«보드게임카페»뿐이라 0행이거나 엉뚱한 업종이 잡힘
    (2026-11-16). 업종 표가 센터 실제 파일과 같은지는 확인하지 못해 «업종 표에 없는 말»이라고만 말합니다.
    """
    hits = biz_matches(column, word)
    if hits is None:
        return None
    table = refs.pos_biz()

    def ko(col: str) -> str:
        return dims.get(col, col)

    def use(col: str, name: str) -> str:
        return f"filters의 column을 {col}, contains를 «{name}»으로"

    common = refs.biz_words().get(word)
    if common and common[1] not in hits:  # 흔한 말: 표의 이름으로 풀어 줌 (카페 → 소분류 커피전문점)
        col, name = common
        got = (
            f"{ko(column)}에서 «{word}»가 든 이름은 {', '.join(f'«{h}»' for h in hits)}뿐입니다"
            if hits
            else f"{ko(column)}에 «{word}»가 든 이름이 없습니다"
        )
        text = f"업종 표에서 {got}. «{word}»는 업종 표의 {ko(col)} «{name}»에 해당합니다"
        return text, [use(col, name)]
    if hits:
        return None
    others = [c for c in table.columns if c.endswith("_nm") and c != column]
    found = [(c, n) for c in others for n in (biz_matches(c, word) or [])]
    names = list(dict.fromkeys(n for c in table.columns if c.endswith("_nm") for n in table[c]))
    close = difflib.get_close_matches(word, names, n=3, cutoff=0.5)
    text = f"업종 표에 없는 말입니다: {ko(column)}에 «{word}»가 든 이름이 없습니다"
    if found:
        text += ". 다른 칸에는 있습니다: " + ", ".join(f"{ko(c)} «{n}»" for c, n in found[:5])
    elif close:
        text += ". 가까운 이름: " + ", ".join(f"«{n}»" for n in close)
    return text, [use(c, n) for c, n in found[:3]]


def plan_check(
    draft: PlanDraft,
    rules: Rules,
    *,
    today: date | None = None,
    hub_coverage: tuple[date, date] | None = None,
    rain_coverage: tuple[date, date] | None = None,
    filter_words: Literal["error", "warn"] = "warn",
) -> PlanCheck:
    """계획 초안 점검. hub_coverage·rain_coverage를 주지 않으면 내장 허브·강수 묶음의 기간을 씁니다.

    filter_words: 업종 표에 없는 거르기 말(FILTER_WORD)의 심각도. AI 계획 루프는 error로 돌려 AI가 고치게
    하고, 화면(폼·확인 화면의 조건 상자)은 사용자가 직접 넣은 말이라 막지 않고 알리기만 합니다 (warn).
    """
    today = today or date.today()
    coverage = hub_coverage if hub_coverage is not None else bundle.coverage()
    rain_cov = rain_coverage if rain_coverage is not None else bundle.rain_coverage()
    specs = {d.id: d for d in load_spec()}
    problems: list[Problem] = []

    def add(code: str, severity: str, field: str, detail: str, suggest: list[str] | None = None) -> None:
        problems.append(
            Problem(code=code, severity=severity, field=field, detail=detail, suggest=suggest or [])
        )

    datasets = []
    for ds_id in draft.dataset_ids:
        if ds_id not in specs:
            add("UNKNOWN_DATASET", "error", "dataset_ids", f"명세 사전에 없는 데이터: {ds_id}")
        elif not any(series(d.id)[-1].id == series(ds_id)[-1].id for d in datasets):
            # 같은 계열의 판(v01·v02)을 둘 다 넣어도 한 번만 봄: 파일 수·주의가 두 번 세이지 않게 (P-20 실측)
            datasets.append(specs[ds_id])
    if datasets and not any(draft.metric_id in d.metrics for d in datasets):
        add("UNKNOWN_DATASET", "error", "metric_id", f"고른 데이터에 지표 {draft.metric_id}가 없습니다")
    for i, f in enumerate(draft.filters):
        dims = {}  # 판이 나뉜 데이터는 모든 판에 있는 칸만 (이어 붙일 때 한 판에 칸이 없으면 못 좁힘)
        for d in datasets:
            per = [{c.en: c.ko for c in filter_columns(get_spec(i))} for i in series_ids([d.id])]
            dims |= {k: v for k, v in per[0].items() if all(k in x for x in per)}
        regional = {c.en: c.ko for d in datasets for c in d.columns if c.role in ("region", "region_attr")}
        if f.column in regional:  # 시군구 등으로 좁히면 비교 지역이 빠져 효과 판정이 틀어짐 (2026-11-09)
            msg = (f"«{regional[f.column]}»은 지역 칸이라 조건으로 쓸 수 없습니다 (비교 지역까지 빠집니다). "
                   "지역은 targets로 정하세요")  # fmt: skip
            add("FILTER_REGION", "error", f"filters[{i}]", msg)
        elif f.column not in dims:
            choices = (
                ", ".join(f"{ko}({en})" for en, ko in dims.items())
                or "없음 (허브 데이터는 거를 칸이 없습니다)"
            )
            msg = f"거를 수 없는 칸입니다: {f.column}. 고를 수 있는 칸: {choices}"
            add("FILTER_COLUMN", "error", f"filters[{i}]", msg)
        elif word := _filter_word(f.column, f.contains, dims):
            add("FILTER_WORD", filter_words, f"filters[{i}]", word[0], word[1])

    emd = refs.emd().set_index("emd_cd")["emd_nm"]
    for i, t in enumerate(draft.targets):
        if t.emd_cd not in emd.index or emd[t.emd_cd] != t.emd_nm:
            add(
                "UNKNOWN_EMD",
                "error",
                f"targets[{i}]",
                f"행정동 코드와 이름이 맞지 않습니다: {t.emd_cd} {t.emd_nm}",
            )

    rng = _fetch_range(draft, rules)
    a_start, a_end = _analysis_range(draft)
    effect = draft.kind in EFFECT_KINDS
    for d in datasets:
        if not analyzable(d):  # 예전엔 분석 실행에서야 오류 화면이 났음 (2026-11-05 화면 점검)
            unit = LEVEL_KO.get(d.region_level, d.region_level)
            why = f"읍면동별 값이 없는 데이터({unit})"
            if d.source == "hub":
                why = "오름이 아직 읽지 못하는 허브 데이터"
            add("NOT_REGIONAL", "error", "dataset_ids",
                f"{d.name_ko}는 {why}라 지역을 비교할 수 없습니다. 읍면동 단위 데이터를 골라 주세요",
                [HUB_ALT])  # fmt: skip
        # 판(_v01·_v02)은 한 계열로: 계열의 첫 판 시작 ~ 마지막 판 끝 (oreum.spec.series)
        members = series(d.id)
        name = series_name(d)
        starts = [m.available_from for m in members if m.available_from]
        first = date.fromisoformat(f"{min(starts)}-01") if starts else None
        last = max(data_end(m, today) for m in members)
        if a_end > last or (first and a_start < first):
            span = f"{min(starts) if starts else '?'} ~ {last}"
            add("DATE_OUT_OF_RANGE", "error", "targets", f"{name}의 자료 기간({span}) 밖입니다")
        elif effect and first and rng.start < first:
            msg = f"{name}는 {min(starts)}부터라 사건 전 비교 기간을 채울 수 없습니다 (현황만 가능)"
            add("DATE_OUT_OF_RANGE", "error", "targets", msg, ["status"])
        months = list(pd.period_range(rng.start, rng.end, freq="M").strftime("%Y-%m"))
        joined = version_months(d.id, months) if d.source == "center" else {}
        if len(joined) > 1:
            parts = ", ".join(
                f"{get_spec(i).name_ko.rsplit('_', 1)[1]} {ms[0]}~{ms[-1]}" for i, ms in joined.items()
            )
            why = ("비교 지역도 같은 달에 함께 바뀌어 효과 판정에는 영향이 작습니다" if effect else
                   "판이 바뀌는 달 앞뒤로 값이 크게 달라지면 판 차이일 수 있습니다")  # fmt: skip
            add("VERSION_JOIN", "warn", "dataset_ids",
                f"{name}는 판이 나뉘어 있어 이어 붙여 봅니다 ({parts}). 판이 바뀌며 집계 방식이 달라졌을 수 "
                f"있습니다. {why}")  # fmt: skip
        if effect and _per_emd_only(d):
            n = len(refs.emd()) * _months(rng.start, rng.end)
            add("PER_EMD_ONLY", "error", "dataset_ids",
                f"읍면동별 조회만 가능: {len(refs.emd())}곳 × {_months(rng.start, rng.end)}개월 = {n}개 파일",
                [HUB_ALT])  # fmt: skip
        if draft.commercial and d.grade == "R":
            add(
                "COMMERCIAL_R",
                "warn",
                "commercial",
                f"{name}는 반출 불가(R) 데이터라 영리 목적이면 제공기관 협의가 필요합니다",
            )
        if draft.kind == "islandwide" and first and rng.start < first:
            years = rules.anomaly.years
            since = min(starts) if starts else "?"
            msg = f"{name}는 {since}부터라 직전 {years}년과 비교할 수 없어 현황만 냅니다"
            add("ANOMALY_SHORT", "warn", "kind", msg)

    if effect:
        for i, t in enumerate(draft.targets):
            length = (t.end - t.start).days + 1 if draft.period == "D" else _months(t.start, t.end)
            limit = rules.windows.max_event_days if draft.period == "D" else rules.windows.max_event_months
            if length > limit:
                unit = "일" if draft.period == "D" else "개월"
                msg = (
                    f"사건이 {length}{unit}로 상한({limit}{unit})보다 깁니다. 기간을 줄이거나 현황으로 보세요"
                )
                add("EVENT_TOO_LONG", "error", f"targets[{i}]", msg, ["status"])
    if draft.period == "M" and draft.targets:
        _monthly(draft, effect, specs, coverage, today, add)
    if effect:
        if draft.period == "D" and not (draft.rain.use and draft.rain.source != "none"):
            add("RAIN_MISSING", "warn", "rain", "강수 자료 없이 판정하면 «약함»까지만 낼 수 있습니다")
        elif draft.period == "D" and draft.rain.source == "kma_asos":
            need = (min(t.start for t in draft.targets) - timedelta(days=rules.windows.baseline_days),
                    max(t.end for t in draft.targets))  # fmt: skip
            if rain_cov is None or need[0] < rain_cov[0] or need[1] > rain_cov[1]:
                have = f"{rain_cov[0]}~{rain_cov[1]}" if rain_cov else "없음"
                msg = f"내장 강수 자료({have})가 이 기간을 덮지 않아 «약함»까지만 낼 수 있습니다"
                add("RAIN_MISSING", "warn", "rain", msg)
    if draft.kind == "islandwide":
        add(
            "ISLANDWIDE",
            "warn",
            "kind",
            "도 전체 사업은 비교 지역이 없어 현황·이례성만 내고, 인과 표현은 쓰지 않습니다",
        )

    if draft.kind in EFFECT_KINDS and draft.metric_id in STEADY_METRICS:
        add(
            "STEADY_METRIC", "warn", "metric_id",
            "거주인구는 그곳에 사는 사람을 센 값이라 행사·사업으로 며칠 사이에 달라지는 지표가 아닙니다. "
            "판정이 나와도 행사의 효과로 읽기 어렵습니다. 방문인구로 바꿔 보세요",
            ["행사·사업의 효과는 방문인구로 볼지 사용자에게 묻기"],
        )  # fmt: skip

    # 데이터마다 그 데이터의 하루 한도(설정 «허브 하루 호출 한도», 기본 1,000회)와 비교 (2026-11-10)
    windows = _fetch_windows(draft, rules)
    _holes(datasets, draft, rng, windows, add)
    need = {d.id: _hub_calls(d, rng, coverage, today, windows) for d in datasets if d.source == "hub"}
    calls = sum(need.values())
    over = [(n, name) for d_id, n in need.items() if (name := dataset_name(d_id)) and n > quota_stop(name)]
    for n, name in over[:1]:
        if windows:  # 받는 것은 구간들뿐: 내장 데이터에 다 들어 있지 않은 구간만 적음
            out = [w for w in windows if not (coverage and coverage[0] <= w.start and w.end <= coverage[1])]
            gap = ", ".join(f"{w.start}~{w.end}" for w in out)
        elif coverage and rng.start < coverage[0]:
            gap = f"{rng.start}~{coverage[0] - timedelta(days=1)}"
        else:
            gap = f"{coverage[1] + timedelta(days=1) if coverage else rng.start}~{rng.end}"
        have = f"{coverage[0]}~{coverage[1]}" if coverage else "없음"
        msg = (
            f"내장 데이터({have})에 없는 {gap}를 받으려면 허브 호출이 {n:,}회 필요해 하루 한도"
            f"({daily_quota(name):,}회)를 넘습니다. "
        )
        if draft.targets:
            core = (min(t.start for t in draft.targets), max(t.end for t in draft.targets))
        else:
            core = (rng.start, rng.end)
        alts = center_alternatives(draft.metric_id, rng.start, rng.end, today, draft.period)
        names = ", ".join(series_name(get_spec(a)) for a in alts)
        if draft.kind == "islandwide":
            # 제주 전체는 보는 기간이 내장 안이어도 예년 같은 기간이 없으면 못 함. 전에는 받을 기간을
            # «사건 기간(2021-07-01~2024-08-31)»이라 적고, 옮길 수 없는 기간을 옮기라고 했음 (2026-11-13)
            alt = f"같은 지표의 센터 CSV({names})로 보거나, " if alts else ""
            msg += (
                f"비교할 예년 같은 기간({rng.start}부터)의 자료가 내장 데이터에 없어 "
                "이대로는 분석할 수 없습니다. "
                f"{alt}허브 한도가 늘었다면 설정 «{SETTING_HUB_QUOTA}»에 적은 뒤 다시 해 주세요"
            )
        elif coverage and coverage[0] <= core[0] and core[1] <= coverage[1]:
            msg += "내장 데이터로 분석합니다 (판정에 꼭 필요한 사건 전 기간이 있으면 그대로 판정)"
        else:  # 사건 기간 자체가 내장 밖이면 «내장 데이터로 분석합니다»는 틀림 (2026-11-10 패키지 점검 ⑤)
            alt = f"같은 지표의 센터 CSV({names})로 보거나, " if alts else ""
            label = "사건 기간" if draft.targets and effect else "보는 기간"
            msg += (
                f"{label}({core[0]}~{core[1]})이 내장 데이터 밖이라 이대로는 분석할 수 없습니다. "
                f"{alt}기간을 내장 데이터 안으로 옮겨 주세요"
            )
        add("HUB_QUOTA", "warn", "fetch_range", msg)

    months = len(months_of(rng, windows))  # 받을 달 수: 쓰는 구간의 달만
    manual = 0
    for d in datasets:
        if d.source == "center":
            regions = len(refs.emd()) if (effect or draft.kind == "islandwide") else len(draft.targets)
            manual += months * (regions if _per_emd_only(d) else 1)
    if draft.rain.use and draft.rain.source == "center_5_02":
        manual += months
    files = FileCount(auto=sum(d.source == "hub" for d in datasets), manual=manual)

    errors = [p for p in problems if p.severity == "error"]
    reasons = [p.code for p in problems]
    if draft.kind in ("status", "islandwide") or any(p.code == "PER_EMD_ONLY" for p in errors):
        cap = "status_only"
    elif errors:
        cap = "undecidable"
    elif any(p.code == "RAIN_MISSING" for p in problems):
        cap = rules.rain.missing_cap
    else:
        cap = "strong"
    expected = Expected(route=ROUTE_OF.get(draft.kind) if effect else None, cap=cap, reasons=reasons)
    return PlanCheck(
        ok=not errors,
        problems=problems,
        files=files,
        fetch_range=rng,
        fetch_windows=windows,
        expected=expected,
        hub_calls_needed=calls,
    )
