"""센터 CSV 이상 파일 (docs/센터_CSV_시험.md 표). 이상마다 처리 방식대로 되는지 봅니다 (2026-11-08).

- silent(조용히 처리): 깨끗한 파일과 합계가 똑같고 메모가 없어야 함 (탭 구분·한글 헤더·쉼표 숫자 등)
- note(알리고 진행): 그 내용이 메모(분석 한계)나 받기 화면 기록(skipped·issues)에 나와야 함
- block(막음): 분석 전에 막히고 까닭을 알려야 함
구조가 다른 4종으로 봅니다: 1-19(월·법정동 코드+이름), 1-07(월·법정동 이름+시),
4-10(일·행정동 코드), 1-32(일·행정동 이름).
"""

from __future__ import annotations

import shutil

import pytest

from oreum.data.ingest import IngestError, center_panel, profile_csv, read_notes
from oreum.data.synthetic_center import ANOMALIES, anomaly_fits
from oreum.spec import metric_label
from tests.center_fixture import status_plan, write_plan_files

DATASETS = ["center:1-19", "center:1-07", "center:4-10", "center:1-32"]


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    """데이터마다 깨끗한 가상 CSV 폴더 하나 (시험마다 복사해서 망가뜨림)."""
    out = {}
    for ds_id in DATASETS:
        folder = tmp_path_factory.mktemp(ds_id.replace(":", "_"))
        plan, check = status_plan(ds_id, months=1)
        write_plan_files(folder, ds_id, plan, check)
        m = profile_csv(folder, plan, check)
        panel, _ = center_panel(m, ds_id, plan.metric_id)
        out[ds_id] = (folder, plan, check, panel)
    return out


def _cases():
    return [(d, n) for d in DATASETS for n in ANOMALIES if anomaly_fits(n, d)]


@pytest.mark.parametrize(("ds_id", "name"), _cases(), ids=[f"{d[7:]}-{n}" for d, n in _cases()])
def test_이상_파일은_정한_대로_처리한다(base, tmp_path, ds_id, name):
    folder, plan, check, clean = base[ds_id]
    work = tmp_path / "csv"
    shutil.copytree(folder, work)
    _, expect, phrase, spoil, _ = ANOMALIES[name]
    spoil(work, ds_id)
    m = profile_csv(work, plan, check)

    # 읽어 볼 수조차 없는 파일: 받기 화면에 까닭과 함께, 앱은 멈추지 않음
    if name in ("A1_빈파일", "A3_엑셀"):
        assert m.skipped and set(m.skipped.values()) <= {"EMPTY_FILE", "UNREADABLE", "NO_HEADER"}
        if name == "A1_빈파일":
            assert m.missing  # 그달은 빠진 달로 보임
        return
    if name == "A2_헤더만":  # 행이 없는 파일: EMPTY로 표시, 그달은 빠진 달
        assert any("EMPTY" in f.issues for f in m.files) and m.missing
        return

    assert not m.unknown_files, m.unknown_files  # 이상이 있어도 어떤 데이터인지는 알아봄
    if expect == "block":
        with pytest.raises(IngestError, match=phrase):
            center_panel(m, ds_id, plan.metric_id)
        return
    panel, unmapped = center_panel(m, ds_id, plan.metric_id)
    notes = read_notes(panel.attrs["read"], unmapped, metric_label(ds_id, plan.metric_id))
    if expect == "silent":
        assert notes == [], notes
        assert len(panel) == len(clean)
        # 깨끗한 파일과 합계가 같음
        assert panel["value"].sum() == pytest.approx(clean["value"].sum(), rel=1e-9)
        if name == "C4_같은파일두번":
            assert any("DUP_FILE" in f.issues for f in m.files)
        return
    assert any(phrase in n for n in notes), (phrase, notes)
    if name in ("C5_중복행", "C6_합계행"):  # 두 번 더해지지 않음: 깨끗한 파일과 합계가 같음
        assert panel["value"].sum() == pytest.approx(clean["value"].sum(), rel=1e-9)


def test_쉼표_숫자는_예전엔_말없이_빠졌다():
    """B1: «1,234»를 to_numeric(errors=coerce)로 읽어 빈 값이 되고 합계에서 빠졌음 → 이제 쉼표를 떼고 읽음."""
    import pandas as pd

    from oreum.data.ingest import read_numbers

    num, stats = read_numbers(pd.Series(["1,234", " 5 ", "*", "", "10 미만", "abc", "-3"]))
    assert list(num[:2]) == [1234, 5] and num[6] == -3
    assert stats == {"missing": 1, "masked": 2, "text": 1, "negative": 1}


def test_날짜는_숫자만_보고_읽는다():
    import pandas as pd

    from oreum.data.ingest import parse_dates

    s = pd.Series(["202401", "2024-01", "2024.01", "20240115", "2024-01-15", "상반기", ""])
    m = parse_dates(s, "M")
    assert m[:5].dt.strftime("%Y-%m-%d").tolist() == ["2024-01-01"] * 5 and m[5:].isna().all()
    d = parse_dates(s, "D")
    assert d[3].strftime("%Y-%m-%d") == "2024-01-15" and d[4].strftime("%Y-%m-%d") == "2024-01-15"


def test_합계_칸만_있는_칸은_빼지_않는다():
    """늘 «전체»인 칸(예: 성별 전체만 주는 파일)의 행을 다 빼면 데이터가 사라짐."""
    import pandas as pd

    from oreum.data.ingest import _drop_totals

    df = pd.DataFrame({"sex": ["전체", "전체"], "emd": ["애월읍", "합계"]})
    out, n = _drop_totals(df, ["sex", "emd"])
    assert n == 1 and out["sex"].tolist() == ["전체"]


def test_판매단가는_더하지_않고_평균으로(tmp_path):
    """1-24 판매단가(unit_price)를 행마다 더해 뜻 없는 값이 됐음 → 같은 지역·달 행의 평균."""
    import pandas as pd

    from oreum.data.ingest import center_panel, profile_csv
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from tests.center_fixture import TODAY, R

    plan, check = status_plan("center:1-24", months=1)
    write_plan_files(tmp_path, "center:1-24", plan, check)
    form = {**plan.model_dump(mode="json"), "metric_id": "unit_price"}
    form["targets"] = [{"emd_nm": t["emd_nm"], "start": t["start"], "end": t["end"]} for t in form["targets"]]
    up = draft_from_form(
        {k: form[k] for k in ("kind", "metric_id", "dataset_ids", "period", "targets")}
        | {"period_range": None, "direction": "two", "commercial": False, "rain_use": False},
        "t",
    )
    m = profile_csv(tmp_path, up, plan_check(up, R, today=TODAY))
    panel, _ = center_panel(m, "center:1-24", "unit_price")
    raw = pd.concat(pd.read_csv(p, dtype=str) for p in sorted(tmp_path.glob("*.csv")))
    assert panel["value"].max() <= pd.to_numeric(raw["unit_price"]).max()  # 평균은 행 값보다 클 수 없음


def test_시험_CSV는_엑셀에서_한글이_보이게_BOM을_붙인다(tmp_path):
    """BOM 없는 UTF-8은 한국어 윈도우 엑셀이 cp949로 읽어 한글이 깨짐 (2026-11-09). 앱은 똑같이 읽음."""
    plan, check = status_plan("center:1-07", months=1)
    paths = write_plan_files(tmp_path, "center:1-07", plan, check)
    assert paths and all(p.read_bytes().startswith(b"\xef\xbb\xbf") for p in paths)
    m = profile_csv(tmp_path, plan, check)
    assert not m.unknown_files and not any(f.issues for f in m.files)


def test_칸이_남는_줄은_세어_알리고_모자란_줄은_버리지_않는다(tmp_path):
    """칸이 남는 줄은 읽을 때 버려지는데, 전에는 세지 않아 조용히 사라졌음 (2026-11-11 설계 점검 B4).
    칸이 모자란 줄(끝이 잘린 줄)은 버려지지 않고 빈칸으로 읽혀, 값·날짜가 빈 행으로 따로 세어짐."""
    from oreum.data.ingest import _read

    p = tmp_path / "a.csv"
    p.write_text("a,b,c\n1,2,3\n4,5,6,7\n8,9\n10,11,12\n13,14,15,16,17\n", encoding="utf-8")
    df = _read(p, "utf-8")
    assert df.attrs["bad_lines"] == 2  # 4칸, 5칸인 줄
    assert df.values.tolist() == [["1", "2", "3"], ["8", "9", ""], ["10", "11", "12"]]
    # 칼럼을 골라 읽을 때(받기 화면의 날짜 확인)는 pandas가 그 줄을 버리지 않아 셀 것이 없음
    only_a = _read(p, "utf-8", usecols=lambda c: c == "a")
    assert only_a.attrs["bad_lines"] == 0 and len(only_a) == 5
    clean = tmp_path / "b.csv"
    clean.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    assert _read(clean, "utf-8").attrs["bad_lines"] == 0


def _break_lines(path, share: float) -> int:
    """자료 줄 가운데 뒤에서부터 share만큼에 칸을 하나 더 붙임 (칸 수가 맞지 않는 줄). 망가뜨린 줄 수.
    (첫 자료 줄에 칸이 넘치면 pandas가 칼럼을 한 칸씩 밀어 읽는 다른 문제가 있어 뒤에서부터.)"""
    raw = path.read_bytes()
    bom = raw[:3] if raw.startswith(b"\xef\xbb\xbf") else b""
    lines = raw[len(bom) :].decode("utf-8").splitlines()
    n = int((len(lines) - 1) * share)
    lines[len(lines) - n :] = [x + ",넘침" for x in lines[len(lines) - n :]]
    path.write_bytes(bom + ("\n".join(lines) + "\n").encode("utf-8"))
    return n


def test_칸_수가_맞지_않는_줄이_절반이_넘으면_분석하지_않는다(tmp_path):
    """깨진 줄은 세어 알리기만 해서, 파일이 거의 다 깨져도 남은 몇 줄로 판정까지 갔음 (2026-11-12).
    값을 못 읽은 행과 같은 기준(절반)으로 막고, 그보다 적으면 전처럼 세어 알림."""
    plan, check = status_plan("center:1-07", months=1)
    paths = write_plan_files(tmp_path, "center:1-07", plan, check)
    whole = [p.read_bytes() for p in paths]
    few = sum(_break_lines(p, 0.3) for p in paths)
    panel, _ = center_panel(profile_csv(tmp_path, plan, check), "center:1-07", plan.metric_id)
    assert few > 0 and panel.attrs["read"]["bad_lines"] == few
    assert any(f"줄 {few:,}개는 읽지 못해 뺐습니다" in n for n in read_notes(panel.attrs["read"], 0, "값"))
    for p, raw in zip(paths, whole, strict=True):
        p.write_bytes(raw)
    many = sum(_break_lines(p, 0.6) for p in paths)
    with pytest.raises(IngestError) as stop:
        center_panel(profile_csv(tmp_path, plan, check), "center:1-07", plan.metric_id)
    assert "칸 수가 맞지 않는 줄이 절반이 넘어" in str(stop.value) and f"{many:,}줄" in str(stop.value)
    assert "넘침" not in str(stop.value)  # 줄의 내용은 문구에 넣지 않음


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("첫 자료 줄만 한 칸 넘침", "d1,A,1,넘침\nd2,B,2\nd3,C,3\n"),
        ("모든 줄 끝에 쉼표", "d1,A,1,\nd2,B,2,\nd3,C,3,\n"),
        ("첫 자료 줄이 두 칸 넘침", "d1,A,1,x,y\nd2,B,2\nd3,C,3\n"),
    ],
)
def test_첫_자료_줄에_칸이_넘쳐도_칼럼이_밀리지_않는다(tmp_path, name, body):
    """첫 자료 줄의 칸이 머리글보다 많으면 pandas가 첫 칸을 줄 이름으로 짐작해 모든 칼럼을 한 칸씩 밀어
    읽었음 (2026-11-12). 줄 끝마다 쉼표가 붙은 멀쩡한 파일도 통째로 못 읽었고, 받기 화면은 날짜 칸에서
    지역을 읽었음. 그 짐작을 끔."""
    from oreum.data.ingest import _read

    p = tmp_path / "a.csv"
    p.write_text("날짜,지역,값\n" + body, encoding="utf-8")
    df = _read(p, "utf-8")
    assert list(df.columns) == ["날짜", "지역", "값"], name
    assert df.values.tolist() == [["d1", "A", "1"], ["d2", "B", "2"], ["d3", "C", "3"]], name
    assert list(df.index) == [0, 1, 2], name  # 첫 칸이 줄 이름으로 빠지지 않음
    only = _read(p, "utf-8", usecols=lambda c: c == "날짜")
    assert only["날짜"].tolist() == ["d1", "d2", "d3"], name  # 받기 화면이 읽는 날짜 칸
