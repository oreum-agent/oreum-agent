"""명세 사전(spec_dict.json)과 search_spec."""

import json

import pytest

from oreum.config import ROOT, SPEC_DICT_PATH
from oreum.data.bundle import POP_METRICS
from oreum.spec import get_spec, load_spec, query_terms, search_spec, spec_hash

PLAN_CASES = [
    case
    for case in (
        json.loads(line) for line in (ROOT / "tests" / "golden" / "plan_cases.jsonl").open(encoding="utf-8")
    )
    if "spec_hits" in case  # P-21~ 는 되묻기·거절 문항이라 검색 정답이 없음
]


def test_명세_사전은_허브_6종과_센터_71종():
    specs = load_spec()
    ids = [d.id for d in specs]
    assert len(ids) == len(set(ids)) == 77
    assert sum(i.startswith("hub:") for i in ids) == 6
    assert sum(i.startswith("center:") for i in ids) == 71  # 데이터 목록 v12


def test_센터_반출_불가_데이터는_R등급():
    # 데이터 목록 v12: 경제·기업·외국인 포함 유동인구는 반출 불가, 교통·와이파이·환경은 가능
    for d in load_spec():
        if d.source == "center":
            cat = d.id.split(":")[1].split("-")[0]
            expect = "R" if cat in {"1", "2"} or d.id in {f"center:4-{i:02d}" for i in range(7, 16)} else "O"
            assert d.grade == expect, d.id


def test_허브_유동인구_지표는_내장_파일과_같다():
    assert get_spec("hub:583").metrics == list(POP_METRICS)


def test_격자_데이터는_격자_단위로_분류():
    # 법정동 칼럼이 같이 있어도 격자가 있으면 읍면동보다 작은 단위(G5)
    for i in ("1-09", "1-10", "1-20", "4-07"):
        assert get_spec(f"center:{i}").region_level == "grid"


def test_끝난_데이터는_마지막_달이_있다():
    ended = {d.id: d.available_to for d in load_spec() if d.available_to}
    assert ended["center:1-01"] == "2018-12" and ended["center:1-02"] == "2017-11"
    assert ended["center:1-07"] == "2025-06"  # v01은 2025-06까지, v02가 2025-05부터 이어 받음
    assert get_spec("center:1-08").available_to is None and get_spec("hub:583").available_to is None
    assert len(ended) == 24 + 12  # 명세 설명에서 읽은 24종 + 조회 화면에서 확인한 포스 계열 12종


def test_포스_계열은_조회_화면에서_확인한_끝_달이_있다():
    """명세 설명에는 끝이 없어 «2018-11~»(지금도 갱신)로 알았고, AI가 센터에 없는 2025-11~2026-10을
    요구했음. 센터 조회 화면의 «외식업 포스 이용 현황» 검색기간은 201811~202510 (2026-11-16 캡처).
    같은 원천인 포스 계열만 넣음. 다른 센터 데이터의 끝 달은 확인되지 않아 넣지 않음."""
    pos = [d for d in load_spec() if "포스" in d.name_ko]
    assert len(pos) == 12 and {d.available_to for d in pos} == {"2025-10"}
    assert get_spec("center:1-08").available_to is None  # 카드 v02 등은 그대로 (모름)
    # 끝 달을 넣어도 명세의 순번은 그대로 (재방문 코드가 순번을 씀)
    ids = [d.id for d in load_spec()]
    assert ids.index("center:1-19") == 21 and ids[:3] == ["hub:583", "hub:613", "hub:612"]
    assert ids.index("hub:589") == 74 and len(ids) == 77


def test_제공처가_바뀐_유동인구_v01도_끝난_달이_있다():
    """«~ 2025.04.30»처럼 «까지» 없는 표기를 못 읽어 끝난 v01을 계속 갱신으로 알았음 (2026-11-09).
    그러면 2025년 11월 계획에 센터에 없는 v01 파일을 받으라고 안내함."""
    assert get_spec("center:4-10").available_to == "2025-04"
    assert get_spec("center:4-12").available_to == "2025-03"
    assert get_spec("center:4-14").available_to == "2025-03"
    assert get_spec("center:4-04").available_to == "2020-09"
    assert get_spec("center:2-01").available_to == "2019-12"  # «2019년 12월 31일 기준»: 한 시점 자료
    for v2 in ("center:4-11", "center:4-13", "center:4-15", "center:4-07"):  # «~ 현재까지»
        assert get_spec(v2).available_to is None


def test_명세_설명에_끝이_적힌_데이터는_모두_마지막_달이_있다():
    """명세 글을 정규식으로 읽은 결과 검증: 마지막 «기간» 구절에 «현재»가 없고 연도가 적혀 있으면
    available_to가 비어 있으면 안 됨 (새 표기가 나와도 여기서 드러나게)."""
    import json
    import re

    from oreum.config import SPEC_DICT_PATH

    raw = json.loads(SPEC_DICT_PATH.read_text(encoding="utf-8"))
    missed = []
    for d in raw["datasets"]:
        periods = [p.split(" - ", 1)[0] for p in (d.get("description") or "").split("기간")[1:]]
        ended = periods and not any("현재" in p for p in periods) and re.search(r"20\d\d", periods[-1])
        if ended and not d.get("available_to"):
            missed.append(d["id"])
    assert missed == []


def test_카드_금액은_건수와_짝지어진다():
    cols = {c.en: c for c in get_spec("center:1-08").columns}
    assert cols["use_amt"].role == "amount" and cols["use_amt"].count_pair == "use_cnt"
    assert cols["bjd"].role == "region"
    assert cols["base_year_month"].format == "YYYYMM"


def test_해시는_12자이고_파일이_같으면_같다():
    h = spec_hash()
    assert len(h) == 12 and h == spec_hash(SPEC_DICT_PATH)


@pytest.mark.golden_fast
@pytest.mark.parametrize("case", PLAN_CASES, ids=[c["id"] for c in PLAN_CASES])
def test_골든_계획_문항의_정답_데이터가_상위_3위_안(case):
    top = [h.id for h in search_spec(case["question"], k=3)]
    assert set(top) & set(case["spec_hits"]), f"{case['id']}: {top}"


def test_검색은_결정적이다():
    q = "애월읍 외식업 매출 2026년 상반기 추이"
    assert search_spec(q) == search_spec(q)


def test_맞는_것이_없으면_빈_목록():
    assert search_spec("asdf qwer") == []


def test_출처_거르기():
    hits = search_spec("방문객", source="hub")
    assert hits and all(h.source == "hub" for h in hits)


def test_한_글자_동의어는_낱말_안에서_펼치지_않는다():
    assert "비→" not in query_terms("제주 전체 소비가 늘었나")
    assert "비→" in query_terms("비 오는 날 방문객")


def test_조사를_떼고_찾는다():
    assert "소비" in query_terms("소비가 늘었나")
