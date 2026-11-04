"""참조표가 서로 맞물리는지 확인합니다."""

import pandas as pd

from oreum.config import REF_DIR
from oreum.data import refs


def test_행정동은_43곳이고_코드는_8자리_고유():
    df = refs.emd()
    assert len(df) == 43
    assert df["emd_cd"].str.fullmatch(r"\d{8}").all()
    assert df["emd_cd"].is_unique and df["emd_nm"].is_unique
    assert list(df["idx"]) == list(range(43))  # 재방문 코드의 6비트 번호
    assert (df["city"] == "제주시").sum() == 26 and (df["city"] == "서귀포시").sum() == 17


def test_법정동은_명세서_73개를_모두_덮고_행정동으로_이어진다():
    b = refs.bjd_to_emd()
    assert b["bjd_nm"].nunique() == 73  # 명세서 1-08 [참고1]
    assert not b.duplicated(["city", "bjd_nm"]).any()
    names = set(zip(refs.emd()["city"], refs.emd()["emd_nm"], strict=True))
    assert set(zip(b["city"], b["emd_nm"], strict=True)) <= names
    # 운영진 답변: 동 지역 법정동은 제주시 40개, 서귀포시 22개
    dong = b[b["bjd_nm"].str.endswith("동")]
    assert (dong["city"] == "제주시").sum() == 40
    assert (dong["city"] == "서귀포시").sum() == 22


def test_법정동으로_나눌_수_없는_행정동은_정방동_천지동뿐():
    # 정방동·천지동은 서귀동 일부로만 이루어져 법정동 단위 센터 데이터(카드·포스)로는 따로 셀 수 없음.
    # 법정동 데이터를 쓸 때는 서귀동 몫이 중앙동으로 들어가므로, 판정 대상·비교 지역에서 둘을 빼야 함.
    uncovered = set(refs.emd()["emd_nm"]) - set(refs.bjd_to_emd()["emd_nm"])
    assert uncovered == {"정방동", "천지동"}


def test_인접표는_대칭이고_자기_자신이_없다():
    adj = refs.adjacency()
    assert len(adj) == 43
    for a, ns in adj.items():
        assert a not in ns
        for b in ns:
            assert a in adj[b]


def test_인접표_상식_검사():
    adj = refs.adjacency()
    code = refs.emd_code
    assert code("안덕면") in adj[code("대정읍")]
    assert code("한경면") in adj[code("대정읍")]
    assert code("남원읍") not in adj[code("대정읍")]  # 섬 반대편
    assert code("성산읍") in adj[code("우도면")]  # 섬은 뱃길로 직접 연결
    assert adj[code("추자면")] == set()


def test_모든_행정동에_관측소가_있다():
    obs = refs.emd_to_observatory()
    assert set(obs) == set(refs.emd()["emd_cd"])
    assert set(obs.values()) <= {"184", "185", "188", "189"}
    assert obs[refs.emd_code("대정읍")] == "185"  # 고산
    assert obs[refs.emd_code("성산읍")] == "188"


def test_정류소는_거의_모두_행정동에_연결된다():
    st = pd.read_csv(REF_DIR / "station_to_emd.csv", dtype=str)
    matched = st["emd_cd"].notna().mean()
    assert matched > 0.99
    assert set(st["emd_cd"].dropna()) <= set(refs.emd()["emd_cd"])


def test_섬에는_섬_안의_정류소만_배정된다():
    # 종달항·성산항처럼 섬 가까운 본섬 항구 정류소가 섬으로 잘못 가면 인접표가 틀어짐
    st = pd.read_csv(REF_DIR / "station_to_emd.csv", dtype={"emd_cd": str})
    udo = st[st["emd_nm"] == "우도면"]
    assert (udo["lon"] >= 126.935).all()
    chuja = st[st["emd_nm"] == "추자면"]
    assert len(chuja) > 0 and (chuja["lat"] >= 33.9).all()
    assert not st[(st["lat"] >= 33.9) & (st["emd_nm"] != "추자면")].shape[0]


def test_사건_후보_방어축제():
    ev = refs.events()
    row = ev[ev["name"].str.contains("제25회")].iloc[0]
    assert row["emd_nm"] == "대정읍"
    assert str(row["start"]) == "2025-11-20" and str(row["end"]) == "2025-11-23"


def test_동의어는_검색어를_펼친다():
    assert "유동인구" in refs.synonyms()["사람"]
