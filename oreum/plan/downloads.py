"""조회표 DownloadTable — 계획에 필요한 센터 CSV를 «무엇을·어떤 조건으로·몇 월» 받을지 줄마다 (화면 설계 4.2).

센터 데이터는 오름이 직접 조회할 수 없습니다. 사용자가 센터 분석실 PC의 데이터 조회 시스템에서 이 표대로
CSV를 내려받아 한 폴더에 모으면, profile_csv가 알아보고 줄마다 받음·빠짐을 표시합니다.

파일 수 계산은 plan_check와 같습니다. 데이콘 답변(2026-11-05): 센터 데이터는 한 번에 한 달씩 받고,
읍면동을 고르지 않으면 전체 읍면동이 한 파일로 받아집니다 → 달마다 한 줄. 센터 운영자에게 미리 받아 달라고
요청할 수도 있어, 조회표를 저장해 건네면 됩니다.
"""

from __future__ import annotations

import pandas as pd

from oreum.data import bundle, refs
from oreum.plan.check import EFFECT_KINDS, _per_emd_only
from oreum.schema.ingest import IngestManifest
from oreum.schema.plan import AutoItem, DownloadTable, ManualItem, PlanCheck, PlanDraft
from oreum.spec import get_spec

WEATHER_ID = "center:5-02"  # 센터 일일 날씨 (강수 출처를 center_5_02로 고른 경우)
WHOLE_REGION = "읍면동 고르지 않음 (전체 읍면동이 한 파일로)"  # 데이콘 답변 2026-11-05


def _months(check: PlanCheck) -> list[str]:
    return list(pd.period_range(check.fetch_range.start, check.fetch_range.end, freq="M").strftime("%Y-%m"))


def _region_text(emd_nm: str, region_level: str) -> str:
    """조회 조건의 지역. 법정동 데이터면 그 행정동에 속한 법정동 이름을 함께 적습니다."""
    if region_level != "bjd":
        return emd_nm
    bjd = refs.bjd_to_emd()
    names = [n for n in bjd.loc[bjd["emd_nm"] == emd_nm, "bjd_nm"] if n != emd_nm]
    return f"{emd_nm} (법정동 {'·'.join(names)} 포함)" if names else emd_nm


def download_table(
    draft: PlanDraft, check: PlanCheck, manifest: IngestManifest | None = None
) -> DownloadTable:
    """계획 → 조회표. manifest를 주면 받은 달은 received=True."""
    months = _months(check)
    missing = {(m.dataset_id, m.month) for m in manifest.missing} if manifest else set()
    got = {f.dataset_id for f in manifest.files} if manifest else set()
    auto, manual = [], []
    cov = bundle.coverage()
    for ds_id in draft.dataset_ids:
        d = get_spec(ds_id)
        if d.source == "hub":
            rng = check.fetch_range
            covered = cov is not None and cov[0] <= rng.start and rng.end <= cov[1]
            status = "bundled" if covered else ("partial" if cov else "unavailable")
            auto.append(AutoItem(dataset_id=ds_id, range=check.fetch_range, status=status))
            continue
        if _per_emd_only(d):
            names = (
                list(refs.emd()["emd_nm"])
                if draft.kind in EFFECT_KINDS or draft.kind == "islandwide"
                else [t.emd_nm for t in draft.targets]
            )
            regions = [_region_text(n, d.region_level) for n in names]
        else:
            regions = [WHOLE_REGION]
        for month in months:
            for region in regions:
                manual.append(
                    ManualItem(
                        seq=len(manual) + 1, dataset_id=ds_id, name_ko=d.name_ko, month=month,
                        conditions={"지역": region, "기간": f"{int(month[:4])}년 {int(month[5:])}월",
                                    "칼럼": "전체 (업종 등은 고르지 않음 — 업종 고르기는 오름이 합니다)"},
                        received=ds_id in got and (ds_id, month) not in missing,
                    )
                )  # fmt: skip
    if draft.rain.use and draft.rain.source == "center_5_02":
        d = get_spec(WEATHER_ID)
        for month in months:
            manual.append(
                ManualItem(
                    seq=len(manual) + 1, dataset_id=WEATHER_ID, name_ko=d.name_ko, month=month,
                    conditions={"지역": "제주 전체", "기간": f"{int(month[:4])}년 {int(month[5:])}월"},
                    received=WEATHER_ID in got and (WEATHER_ID, month) not in missing,
                )
            )  # fmt: skip
    return DownloadTable(total_files=len(manual), auto=auto, manual=manual, checklist_mode=bool(manual))


def table_rows(table: DownloadTable) -> list[dict[str, str]]:
    """화면에 보여 줄 줄 (데이터 값 없음, 조회 조건만)."""
    return [
        {
            "번호": str(m.seq),
            "데이터": m.name_ko,
            "지역": m.conditions.get("지역", ""),
            "기간": m.conditions.get("기간", m.month),
            "상태": "✓ 받음" if m.received else "대기",
        }
        for m in table.manual
    ]
