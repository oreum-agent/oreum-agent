"""센터 데이터 21종 전부를 실제 사용자와 같은 길(CSV 폴더 → 반입 기록 → 분석)로 끝까지 (2026-11-08).

전에는 가상 데이터가 외식업 포스(1-19) 하나뿐이라, 지역 칸에 이름이 든 7종(KeyError로 멈춤)과
시 칼럼이 없는 3종(늘 막힘)이 드러나지 않았습니다. docs/센터_CSV_시험.md
"""

from __future__ import annotations

import pytest

from oreum.data.ingest import expected_months, profile_csv
from oreum.pipeline import analyze
from oreum.report import messages as msg
from oreum.spec import get_spec, series_ids
from tests.center_fixture import TARGET, R, center_ids, islandwide_plan, status_plan, write_plan_files


def test_고를_수_있는_센터_데이터는_21종이다():
    assert len(center_ids()) == 21


@pytest.mark.parametrize("ds_id", center_ids())
def test_센터_데이터마다_CSV를_읽어_현황까지_낸다(ds_id, tmp_path):
    plan, check = status_plan(ds_id)
    write_plan_files(tmp_path, ds_id, plan, check)
    m = profile_csv(tmp_path, plan, check)
    assert not m.unknown_files and not m.skipped and m.files
    # 다른 데이터로 잘못 알아보지 않음 (v02는 전년 대비용 앞 달이 v01 판일 수 있음)
    assert ds_id in {f.dataset_id for f in m.files} and {f.dataset_id for f in m.files} <= set(
        series_ids([ds_id])
    )
    a = analyze(plan, check, R, manifest=m)
    assert not a.errors and a.status is not None
    assert a.status.index_series and a.status.level_series  # 대상 지역 값이 실제로 나옴
    assert all(p.value > 0 for p in a.status.level_series)
    d = get_spec(ds_id)  # 전년 자료가 있으면 증감률도 (한 시점 자료·2025년 시작 자료는 없음)
    one_point = d.available_to is not None and d.available_to == d.available_from
    assert a.status.yoy or one_point or d.available_from > "2025-01"
    # 깨끗한 파일은 뺄 행이 없음
    assert not any("뺐습니다" in n or "빼고 셌습니다" in n for n in a.notes), a.notes


@pytest.mark.parametrize("ds_id", center_ids())
def test_센터_데이터마다_제주_전체도_멈추지_않고_끝까지_간다(ds_id, tmp_path):
    """제주 전체는 43곳을 모두 더하려다, 41곳뿐인 법정동 데이터와 제주시만 있는 데이터에서 KeyError로
    멈췄음: 21종 가운데 9종 (2026-11-16 전수 검사). 현황 시험만 21종을 돌고 제주 전체는 돌지 않았음."""
    plan, check = islandwide_plan(ds_id)
    if not check.ok:  # 자료 기간이 3년이 안 되는 데이터: 계획 확인에서 까닭과 함께 막힘 (분석까지 가지 않음)
        assert any(p.severity == "error" and p.detail for p in check.problems)
        return
    write_plan_files(tmp_path, ds_id, plan, check)
    a = analyze(plan, check, R, manifest=profile_csv(tmp_path, plan, check))
    assert not a.errors and a.status is not None and a.status.index_series
    absent = any(msg.ISLAND_ABSENT.split("{")[0] in x for x in a.notes)
    if get_spec(ds_id).region_level == "bjd":  # 정방동·천지동은 법정동 안내로
        assert any("정방동" in x for x in a.notes)
    if ds_id == "center:5-04":  # 제주시만 있는 데이터: 무엇의 합계인지 알림
        assert absent and "제주 전체가 아니라" in " ".join(a.notes)
    if ds_id == "center:1-32":  # 43곳이 다 있는 데이터
        assert not absent


@pytest.mark.parametrize("ds_id", ["center:1-12", "center:1-14", "center:1-16"])
def test_시_칼럼이_없는_법정동_데이터도_이름으로_묶는다(ds_id, tmp_path):
    """전에는 «시·법정동 이름 칼럼을 찾지 못했습니다»로 늘 막혔음."""
    assert not any(c.en in ("city", "city_nm") for c in get_spec(ds_id).columns)
    plan, check = status_plan(ds_id, months=1)
    write_plan_files(tmp_path, ds_id, plan, check)
    a = analyze(plan, check, R, manifest=profile_csv(tmp_path, plan, check))
    assert not a.errors


def test_대상_지역_행이_없으면_멈추지_않고_알린다(tmp_path):
    """5-04(대형폐기물 현황_제주시)는 제주시만 있음. 서귀포 지역을 고르면 전에는 KeyError로 화면이 멈췄음."""
    from oreum.pipeline import NotReady
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form

    plan, check = status_plan("center:5-04", months=1)
    write_plan_files(tmp_path, "center:5-04", plan, check)
    t = plan.targets[0]
    form = {"kind": "status", "metric_id": plan.metric_id, "dataset_ids": plan.dataset_ids, "period": "D",
            "targets": [{"emd_nm": "중문동", "start": str(t.start), "end": str(t.end)}], "period_range": None,
            "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    other = draft_from_form(form, "시험")
    check2 = plan_check(other, R, today=check.fetch_range.end)
    with pytest.raises(NotReady, match="중문동 행이 없습니다"):
        analyze(other, check2, R, manifest=profile_csv(tmp_path, other, check2))
    assert TARGET  # 기본 대상(애월읍)은 제주시


def test_끌어다_놓은_파일은_폴더와_같은_결과를_낸다(tmp_path):
    """업로드(메모리)와 폴더 경로가 같은 읽기 코드를 탑니다. 디스크에 복사하지 않음."""
    from oreum.data.ingest import add_upload, center_panel, clear_uploads, map_unknown, profile_paths

    plan, check = status_plan("center:1-07", months=1)
    paths = write_plan_files(tmp_path, "center:1-07", plan, check)
    by_folder = profile_csv(tmp_path, plan, check)
    clear_uploads()
    keys = [add_upload(p.name, p.read_bytes()) for p in paths]
    by_upload = profile_paths(keys, plan, check)
    assert [f.sha256 for f in by_upload.files] == [f.sha256 for f in by_folder.files]
    assert by_upload.missing == by_folder.missing
    a, _ = center_panel(by_folder, "center:1-07", plan.metric_id)
    b, _ = center_panel(by_upload, "center:1-07", plan.metric_id)
    assert a.equals(b)
    assert all(f.path.startswith("upload://") for f in by_upload.files)
    # 모르는 파일도 업로드에서 칼럼 연결 (folder=None)
    odd = paths[0].read_text(encoding="utf-8").replace("base_year_month", "ym", 1)
    m = profile_paths([add_upload("odd.csv", odd.encode("utf-8"))], plan, check)
    assert m.unknown_files == ["odd.csv"]
    cmap = {c: ("ym" if c == "base_year_month" else c) for c in get_spec("center:1-07").fingerprint}
    m = map_unknown(m, None, "odd.csv", "center:1-07", cmap, plan, check)
    assert not m.unknown_files and m.files[0].match == "user_mapped"
    clear_uploads()


def test_판_경계에_걸친_현황은_두_판_파일을_이어_읽는다(tmp_path):
    """2025년 1~12월 내국인 유동인구: 1~4월은 v01(4-10), 5~12월은 v02(4-11) 파일 (2026-11-09).
    예전엔 한 계획에 담을 수 없었음."""
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from tests.center_fixture import TODAY

    form = {"kind": "status", "metric_id": "pop_visit", "dataset_ids": ["center:4-10"], "period": "D",
            "targets": [{"emd_nm": "애월읍", "start": "2025-01-01", "end": "2025-12-31"}],
            "period_range": None, "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    plan = draft_from_form(form, "시험")
    check = plan_check(plan, R, today=TODAY)
    paths = write_plan_files(tmp_path, "center:4-10", plan, check)
    m = profile_csv(tmp_path, plan, check)
    assert not m.missing and not m.unknown_files
    assert {f.dataset_id for f in m.files} == {"center:4-10", "center:4-11"}  # 판마다 알아봄
    a = analyze(plan, check, R, manifest=m)
    assert not a.errors and a.status is not None
    months = {p.date.strftime("%Y-%m") for p in a.status.level_series}
    assert len(months) == 12 and len(paths) == 24  # 전년 대비용 앞 12개월(2024년)도 받음


def test_올린_파일_보관함을_바꾸면_다른_보관함은_건드리지_않는다():
    """화면(session)마다 제 보관함을 쓰게 (use_uploads). 지우기·찾기 모두 지금 보관함 안에서만."""
    import threading

    from oreum.data import ingest
    from oreum.data.ingest import IngestError, add_upload, clear_uploads, upload_path, use_uploads

    mine, yours = {}, {}

    def screen(store, name, out):
        use_uploads(store)
        out.append(add_upload(name, name.encode()))

    keys: list[str] = []
    for store, name in ((mine, "a.csv"), (yours, "b.csv")):
        t = threading.Thread(target=screen, args=(store, name, keys))
        t.start()
        t.join()
    assert list(mine) == [keys[0]] and list(yours) == [keys[1]]

    def clear_mine():
        use_uploads(mine)
        clear_uploads()
        with pytest.raises(IngestError):
            upload_path("b.csv")  # 남의 보관함의 파일은 이름으로도 찾지 못함

    t = threading.Thread(target=clear_mine)
    t.start()
    t.join()
    assert not mine and list(yours) == [keys[1]]
    assert not ingest._UPLOADS  # 보관함을 정한 화면은 공용 자리를 쓰지 않음


# ---------------------------------------------------------------- 쓰는 달만 요구 (2026-11-16)

USED_ONLY = [
    ("center:1-32", "islandwide", 3, 12, 39),  # 탐나는전(일): 석 달 × 4년. 전에는 39개월치를 요구
    ("center:1-19", "islandwide", 3, 12, 39),  # 포스(월, 법정동)
    ("center:1-19", "status", 6, 12, 18),  # 여섯 달 현황: 그 달들과 전년 같은 달들
    ("center:1-32", "status", 1, 2, 13),  # 일 단위 한 달 현황: 그달과 전년 그달
    (
        "center:1-19",
        "status",
        3,
        15,
        15,
    ),  # 월 단위 석 달: 점이 4개 미만이라 추이 그림이 앞 달까지 그림 → 다 받음
]


@pytest.mark.parametrize(("ds_id", "kind", "view", "asked", "before"), USED_ONLY)
def test_결과에_쓰지_않는_달의_CSV는_요구하지_않는다(ds_id, kind, view, asked, before, tmp_path):
    """제주 전체와 현황은 보는 기간과 예년(전년) 같은 기간만 쓰는데, 그 사이 달까지 통째로 요구했음.
    탐나는전 석 달을 보는 데 39개월치 (2026-11-16 사용자 제보). 그 사이 달을 빼도 결과가 같은지 봄."""
    import json

    plan, check = islandwide_plan(ds_id, view) if kind == "islandwide" else status_plan(ds_id, view)
    months = [m for ms in expected_months(plan, check).values() for m in ms]
    assert len(months) == asked == check.files.manual
    whole = check.model_copy(update={"fetch_windows": []})  # 전처럼 받을 기간을 통째로
    every = [m for ms in expected_months(plan, whole).values() for m in ms]
    assert len(every) == before and set(months) <= set(every)

    def result(c):
        a = analyze(plan, c, R, manifest=profile_csv(tmp_path, plan, c))
        parts = [a.status, a.anomaly]
        return json.dumps([p.model_dump(mode="json") if p else None for p in parts], sort_keys=True)

    files = write_plan_files(tmp_path, ds_id, plan, whole)
    full = result(whole)
    for f in files:  # 요구하지 않는 달의 파일을 지움
        if not any(m.replace("-", "") in f.name for m in months):
            f.unlink()
    m = profile_csv(tmp_path, plan, check)
    assert not m.missing  # 남은 파일만으로 «빠진 달 없음»
    assert result(check) == full


def _gen():
    """scripts/gen_center_csv.py를 모듈로 (시험 CSV 묶음을 만드는 스크립트)."""
    import importlib.util

    from oreum.config import ROOT

    spec = importlib.util.spec_from_file_location("gen_center_csv", ROOT / "scripts" / "gen_center_csv.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_시험_CSV_묶음에는_센터_CSV가_필요한_추천_카드마다_폴더가_있다():
    """2026-11-18 사용자: 추천 «애월 외식업 현황»을 눌렀는데 묶음의 포스 파일은 다른 달이라
    «파일이 없어요»에서 막혔음. 추천이 늘거나 기간이 바뀌면 묶음도 따라가게 화면의 추천 목록과 맞춰 봄."""
    import sys

    from oreum.config import ROOT

    if str(ROOT / "app") not in sys.path:  # 이 시험만 따로 돌려도 views를 찾게
        sys.path.insert(0, str(ROOT / "app"))
    from views.ask import PRESETS

    gen = _gen()
    center = {
        name: (ds, metric, list(regions), str(start), str(end))
        for name, (ds, metric, kind, regions, start, end) in PRESETS.items()
        if ds.startswith("center:")
    }
    assert center and center == gen.PRESET_PLANS


def test_추천_카드용_폴더의_파일로_그_추천이_끝까지_분석된다(tmp_path):
    gen = _gen()
    (line,) = gen.write_presets(tmp_path)
    folder = tmp_path / "추천" / "애월_외식업_현황"
    assert "파일 12개" in line and len(list(folder.glob("*.csv"))) == 12  # 2025-01 ~ 06과 전년 같은 달
    _, plan, check = gen.preset_plan("애월 외식업 현황")
    m = profile_csv(folder, plan, check)
    assert not m.unknown_files and not m.skipped
    a = analyze(plan, check, R, manifest=m)
    assert a.status.total_growth_pct is not None and a.status.rank is not None
