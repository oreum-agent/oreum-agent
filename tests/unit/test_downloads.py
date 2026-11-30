"""조회표 — 계획에 필요한 센터 CSV를 줄마다 (데이터 값 없이 조회 조건만)."""

from datetime import date

from oreum.config import SYNTHETIC_DIR
from oreum.data.ingest import profile_csv
from oreum.plan.check import plan_check
from oreum.plan.downloads import WHOLE_REGION, download_table, table_rows
from oreum.plan.form import draft_from_form
from oreum.rules import default_rules
from oreum.schema.ingest import MissingItem

R = default_rules()
TODAY = date(2026, 11, 5)
POS = {
    "kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
    "targets": [{"emd_nm": "애월읍", "start": "2025-01-01", "end": "2025-06-30"}],
}  # fmt: skip


def planned(form):
    d = draft_from_form(form, "시험")
    return d, plan_check(d, R, today=TODAY)


def test_조회표는_계획_점검의_파일_수와_같다():
    d, c = planned(POS)
    t = download_table(d, c)
    assert t.total_files == c.files.manual == 12  # 상반기 6개월 + 전년 상반기 6개월 (그 사이 달은 쓰지 않음)
    assert [m.month for m in t.manual][:2] == ["2024-01", "2024-02"] and t.manual[-1].month == "2025-06"
    row = table_rows(t)[0]
    # 데이콘 답변(2026-11-05): 읍면동을 고르지 않으면 전체 읍면동이 한 파일 → 지역 조건 없이 달마다 한 줄
    assert row["데이터"] == "외식업 포스 이용 현황(읍면동)" and row["지역"] == WHOLE_REGION
    assert (row["번호"], row["기간"], row["상태"]) == ("1", "2024년 1월", "대기")
    assert "전체" in t.manual[0].conditions["칼럼"]  # 업종은 고르지 않고 받음


def test_받은_달은_받음으로_빠진_달은_대기로():
    d, c = planned(POS)
    m = profile_csv(SYNTHETIC_DIR / "center" / "1-19", d, c)
    assert all(x.received for x in download_table(d, c, m).manual)
    m2 = m.model_copy(update={"missing": [MissingItem(dataset_id="center:1-19", month="2025-03")]})
    states = {x.month: x.received for x in download_table(d, c, m2).manual}
    assert states["2025-03"] is False and states["2025-02"] is True


def test_허브만_쓰는_계획은_받을_파일이_없다():
    hub = {
        "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
        "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}], "rain_use": True,
    }  # fmt: skip
    d, c = planned(hub)
    t = download_table(d, c)
    assert t.total_files == 0 and not t.checklist_mode and t.auto[0].dataset_id == "hub:583"


def test_센터_날씨를_강수로_쓰면_달마다_한_줄_더():
    d, c = planned({**POS, "rain_use": True, "rain_source": "center_5_02"})
    t = download_table(d, c)
    assert t.total_files == c.files.manual == 24 and t.manual[-1].dataset_id == "center:5-02"
