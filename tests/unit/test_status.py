"""현황(compute_status)과 이례성(compute_anomaly)."""

from dataclasses import replace
from datetime import date

import pytest

from oreum.analysis.status import _wording, compute_anomaly, compute_status
from oreum.data import refs
from oreum.data.synthetic import Effect, SynthConfig, make_panel, to_monthly
from oreum.rules import default_rules

R = default_rules()
AEWOL = refs.emd_code("애월읍")
CFG4 = SynthConfig(start=date(2021, 1, 1), days=1461)  # 2021~2024 (4년)


@pytest.fixture(scope="module")
def daily():
    return make_panel(SynthConfig(), 0).panel  # 2023-01-02 ~ 2024-12-31


def test_현황은_지수_수준_증감률_순위(daily):
    st = compute_status(daily, [AEWOL], date(2024, 2, 1), date(2024, 6, 30))  # 패널은 2023-01-02부터
    assert len(st.index_series) == len(st.level_series) == 151
    assert sum(p.index for p in st.index_series) / 151 == pytest.approx(100, abs=1e-3)
    assert [p.date.month for p in st.yoy] == [2, 3, 4, 5, 6]
    assert st.total_growth_pct is not None
    assert st.rank is not None and st.rank.of == 43 and 1 <= st.rank.value <= 43
    assert st.base == "조회 기간 평균 = 100"


def test_전년_자료가_모자라면_증감률이_없다(daily):
    st = compute_status(daily, [AEWOL], date(2024, 1, 1), date(2024, 3, 31))
    assert [p.date.month for p in st.yoy] == [2, 3]  # 2023년 1월은 1일이 없음
    assert st.total_growth_pct is None


def test_전년_자료가_없으면_증감률이_없다(daily):
    st = compute_status(daily, [AEWOL], date(2023, 3, 1), date(2023, 5, 31))
    assert st.yoy == [] and st.total_growth_pct is None


def test_여러_지역_현황은_합계이고_순위가_없다(daily):
    two = [AEWOL, refs.emd_code("한림읍")]
    st = compute_status(daily, two, date(2024, 3, 1), date(2024, 3, 31))
    one = compute_status(daily, [AEWOL], date(2024, 3, 1), date(2024, 3, 31))
    assert st.rank is None
    assert all(a.value > b.value for a, b in zip(st.level_series, one.level_series, strict=True))


def test_월_단위_현황(daily):
    st = compute_status(to_monthly(daily), [AEWOL], date(2024, 1, 1), date(2024, 12, 31))
    assert len(st.level_series) == 12 and len(st.yoy) == 12


def test_이례성은_직전_3년이_있어야_계산():
    short = make_panel(SynthConfig(), 0).panel
    assert compute_anomaly(short, date(2024, 7, 1), date(2024, 8, 31), R) is None


def test_도_전체_효과를_심으면_이례성_z가_크다():
    codes = tuple(refs.emd()["emd_cd"])
    hit = Effect(codes, date(2024, 7, 1), 62, 0.30)
    sp = make_panel(replace(CFG4, effects=(hit,)), 0)
    an = compute_anomaly(sp.panel, date(2024, 7, 1), date(2024, 8, 31), R)
    assert an is not None and an.years == [2021, 2022, 2023]
    assert an.island_z > 2 and "높았습니다" in an.wording
    assert len(an.by_emd) == 43 and [e.rank for e in an.by_emd] == list(range(1, 44))
    assert an.causal_blocked


def test_이례성_문구에는_인과_표현이_없다():
    for z in (-3, -1.5, 0, 1.5, 3):
        text = _wording(z, [2021, 2022, 2023])
        assert not any(w in text for w in ("덕분", "효과", "때문"))
    assert _wording(0.2, [2021, 2022, 2023]) == "도 전체는 예년(2021~2023년 같은 기간)보다 비슷했습니다"
