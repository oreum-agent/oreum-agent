"""현황에서 더 읽어 낸 값: 규모(합계·평균) · 시기(가장 많은 달·적은 달) · 요일(평일 대 주말) (2026-11-17).

전에는 현황 보고서의 숫자가 전년 대비와 순위 둘뿐이라 «언제 제일 많이 오나», «하루에 몇 명»에 답하지 못했음.
- 계산은 현황 결과의 수준 계열에서만 (새로 데이터를 읽지 않음), 손으로 정한 값과 견줌
- 값(수준)은 공개 데이터(O등급)에서만 글·표로 나가고, 센터 데이터(R등급)는 달 이름과 많고 적음만.
  반출 점검은 숫자에 붙인 이름표만 보므로, 여기서는 보고서·기록의 글자에서 실제 값을 찾아 새지 않았는지 봅니다
- 효과 판정·제주 전체의 보고서는 달라지지 않음
"""

import json
import re
from datetime import date, timedelta

import pytest
from docx import Document

from oreum.analysis.facts import MIN_DOW_DAYS, MIN_MONTHS, has_total, status_facts, unit_of
from oreum.config import ROOT, SYNTHETIC_DIR
from oreum.pipeline import analyze, finish
from oreum.plan.check import plan_check
from oreum.plan.form import draft_from_form
from oreum.report import figures, render
from oreum.report import messages as msg
from oreum.report.render import fact_texts, fact_tiles, fmt_level, month_label, report_blocks
from oreum.rules import default_rules
from oreum.schema.results import LevelPoint, StatusResult

R = default_rules()
TODAY = date(2026, 11, 16)
HUB = {
    "kind": "status", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "period_range": None, "direction": "two", "commercial": False, "rain_use": False,
}  # fmt: skip
CENTER = {**HUB, "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M"}


def _targets(names, start, end):
    return [{"emd_nm": n, "start": start, "end": end} for n in names]


def _planned(form):
    d = draft_from_form(form, "(폼 입력)")
    return d, plan_check(d, R, today=TODAY)


def _status(points):
    return StatusResult(level_series=[LevelPoint(date=d, value=v) for d, v in points], base="b")


def _days(start: date, end: date, value):
    """start~end 날마다 value(d) 값."""
    n = (end - start).days + 1
    return [(start + timedelta(days=i), float(value(start + timedelta(days=i)))) for i in range(n)]


def _docx_text(path) -> str:
    d = Document(str(path))
    cells = [c.text for t in d.tables for row in t.rows for c in row.cells]
    return "\n".join([*(p.text for p in d.paragraphs), *cells])


@pytest.fixture(scope="module")
def hub_one():
    """한림읍 2025-09-01~2026-08-31 내장 내국인 유동인구 (공개 데이터, 일 단위, 열두 달)."""
    return analyze(*_planned({**HUB, "targets": _targets(["한림읍"], "2025-09-01", "2026-08-31")}), R)


@pytest.fixture(scope="module")
def hub_two():
    return analyze(
        *_planned({**HUB, "targets": _targets(["애월읍", "한림읍"], "2025-09-01", "2026-08-31")}), R
    )


def _center(names):
    from oreum.data.ingest import profile_csv

    d, c = _planned({**CENTER, "targets": _targets(names, "2025-01-01", "2025-06-30")})
    return analyze(d, c, R, manifest=profile_csv(SYNTHETIC_DIR / "center" / "1-19", d, c))


@pytest.fixture(scope="module")
def center_one():
    """가상 센터(반출 불가 등급) 포스 매출, 애월읍 2025 상반기 (월 단위)."""
    return _center(["애월읍"])


@pytest.fixture(scope="module")
def center_two():
    return _center(["애월읍", "한림읍"])


# ---------------------------------------------------------------- 계산 (손으로 정한 값과 견줌)


def test_일_단위_석_달의_합계_평균_가장_많은_달_주말_배수():
    """2025년 1~3월: 1월 하루 10, 2월 하루 30, 3월 하루 20. 주말에는 두 배."""
    base = {1: 10, 2: 30, 3: 20}
    pts = _days(date(2025, 1, 1), date(2025, 3, 31), lambda d: base[d.month] * (2 if d.weekday() >= 5 else 1))
    f = status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 3, 31))
    weekend = {m: sum(1 for d, _ in pts if d.month == m and d.weekday() >= 5) for m in base}
    days = {1: 31, 2: 28, 3: 31}
    want = {m: base[m] * (days[m] + weekend[m]) for m in base}  # 주말은 한 번 더 셈
    assert (f.n, f.gaps) == (90, 0)
    assert f.total == sum(want.values()) and f.mean == pytest.approx(f.total / 90)
    assert [(m.month, m.total, m.n) for m in f.months] == [
        (date(2025, m, 1), want[m], days[m]) for m in (1, 2, 3)
    ]
    assert f.peak.month == date(2025, 2, 1) and f.low.month == date(2025, 1, 1)
    assert f.peak_ratio == pytest.approx((want[2] / 28) / (want[1] / 31))
    wd = sum(v for d, v in pts if d.weekday() < 5) / sum(1 for d, _ in pts if d.weekday() < 5)
    we = sum(v for d, v in pts if d.weekday() >= 5) / sum(1 for d, _ in pts if d.weekday() >= 5)
    assert (f.weekday_mean, f.weekend_mean) == (pytest.approx(wd), pytest.approx(we))
    assert f.weekend_ratio == pytest.approx(we / wd) and len(f.dow) == 7
    assert f.dow[5] > f.dow[0]  # 토요일 평균이 월요일 평균보다 큼


def test_월별_합의_합과_평일_주말_합이_기간_합계와_같다(hub_one):
    f = hub_one.facts
    pts = hub_one.status.level_series
    assert sum(m.total for m in f.months) == pytest.approx(f.total)  # 열두 달을 다 덮은 기간
    wd = sum(p.value for p in pts if p.date.weekday() < 5)
    we = sum(p.value for p in pts if p.date.weekday() >= 5)
    assert wd + we == pytest.approx(f.total)
    assert f.weekday_mean == pytest.approx(wd / sum(1 for p in pts if p.date.weekday() < 5))
    assert f.total == pytest.approx(sum(p.value for p in pts)) and f.n == len(pts) == 365


def test_지역별_합계를_더하면_합친_값과_같다(hub_two):
    each = hub_two.region_facts
    assert len(each) == 2 and all(f is not None for f in each)
    assert sum(f.total for f in each) == pytest.approx(hub_two.facts.total)


def test_달이_셋보다_적으면_가장_많은_달을_말하지_않는다():
    pts = _days(date(2025, 1, 1), date(2025, 2, 28), lambda d: d.month)
    f = status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 2, 28))
    assert len(f.months) == 2 < MIN_MONTHS and f.peak is None and f.low is None and f.peak_ratio is None
    assert f.weekend_ratio is not None  # 요일은 두 주가 넘으면 냄


def test_달_중간에서_시작하거나_끝난_달과_빈_날이_있는_달은_뺀다():
    pts = _days(date(2025, 1, 15), date(2025, 5, 10), lambda d: d.month)
    pts = [(d, v) for d, v in pts if d != date(2025, 3, 7)]  # 3월에 빈 날 하루
    f = status_facts(_status(pts), "D", date(2025, 1, 15), date(2025, 5, 10))
    assert [m.month.month for m in f.months] == [2, 4]  # 1월·5월은 달 중간, 3월은 빈 날
    assert f.gaps == 1 and f.peak is None  # 다 덮은 달이 둘뿐


def test_월_단위_자료는_요일이_없고_달_값으로_비교한다():
    pts = [(date(2025, m, 1), v) for m, v in [(1, 5.0), (2, 9.0), (3, 7.0), (4, 3.0)]]
    f = status_facts(_status(pts), "M", date(2025, 1, 1), date(2025, 4, 30))
    assert (f.n, f.gaps, f.total, f.mean) == (4, 0, 24.0, 6.0)
    assert f.peak.month == date(2025, 2, 1) and f.low.month == date(2025, 4, 1) and f.peak_ratio == 3.0
    assert f.weekend_ratio is None and f.weekday_mean is None and f.dow is None


def test_두_주가_안_되면_요일을_말하지_않고_값이_없으면_아무것도_없다():
    pts = _days(date(2025, 1, 1), date(2025, 1, 10), lambda d: 1)
    f = status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 1, 10))
    assert f.n == 10 < MIN_DOW_DAYS and f.weekend_ratio is None and f.dow is None
    assert status_facts(_status([]), "D", date(2025, 1, 1), date(2025, 1, 10)) is None
    assert status_facts(None, "D", date(2025, 1, 1), date(2025, 1, 10)) is None


def test_달마다_값이_같으면_가장_많은_달이_없고_같은_값이면_앞선_달을_고른다():
    same = [(date(2025, m, 1), 4.0) for m in (1, 2, 3)]
    assert status_facts(_status(same), "M", date(2025, 1, 1), date(2025, 3, 31)).peak is None
    tie = [(date(2025, m, 1), v) for m, v in [(1, 9.0), (2, 9.0), (3, 2.0), (4, 2.0)]]
    f = status_facts(_status(tie), "M", date(2025, 1, 1), date(2025, 4, 30))
    assert f.peak.month == date(2025, 1, 1) and f.low.month == date(2025, 3, 1)


def test_단위를_아는_지표만_합계를_말한다():
    assert [unit_of(m) for m in ("bus_users", "pos_user", "card_user")] == ["명"] * 3
    # 유동인구는 값을 말하되 «명»을 붙이지 않음: 사람 수가 아니라 추정값 (제주 전체로 더하면 인구의 18배쯤)
    pops = ("pop_visit", "pop_visit_cn", "pop_visit_fs", "pop_resident", "pop_resident_fl", "pop_worker")
    assert [unit_of(m) for m in pops] == [""] * 6
    assert [unit_of(m) for m in ("pos_amt", "card_amt", "amount")] == ["원"] * 3
    assert [unit_of(m) for m in ("pos_cnt", "card_cnt", "cnt")] == ["건"] * 3
    assert [unit_of(m) for m in ("temp_avg", "rain_mm", "store_cnt", "unit_price")] == [None] * 4
    # 이름으로 짐작하지 않음: «bus_»로 시작해도 노선 거리·정류소 수는 사람 수가 아님
    assert [unit_of(m) for m in ("bus_route_length", "bus_station_count", "sale_amt")] == [None] * 3
    # 평균은 말해도 기간 합계는 뜻이 없는 지표 (날마다의 머릿수, 달마다 센 이용자 수)
    assert [has_total(m) for m in ("pop_visit", "pos_amt", "card_cnt", "bus_users")] == [True] * 4
    assert [has_total(m) for m in ("pop_resident", "pop_worker", "pos_user", "card_user", "temp_avg")] == [
        False
    ] * 5


def test_현황_계획에서만_내고_효과_판정과_제주_전체에서는_내지_않는다(hub_one):
    assert hub_one.facts is not None and hub_one.region_facts == []
    effect = {
        **HUB,
        "kind": "single",
        "rain_use": True,
        "targets": _targets(["대정읍"], "2024-11-28", "2024-12-01"),
    }
    island = {
        **HUB,
        "kind": "islandwide",
        "targets": [],
        "period_range": {"start": "2026-07-01", "end": "2026-08-31"},
    }
    for form in (effect, island):
        a = analyze(*_planned(form), R)
        assert a.status is not None and a.facts is None and a.region_facts == []


# ---------------------------------------------------------------- 공개 데이터: 값이 글·표로 나옴


def test_공개_데이터_보고서에_규모_시기_요일_문장과_표가_나온다(hub_one, tmp_path):
    res, _ = finish(hub_one, R, runs_dir=tmp_path, run_id="hub")
    assert res.gate.passed
    f = hub_one.facts
    files = {p.relative_to(tmp_path / "hub").as_posix() for p in res.files}
    assert {"tables/tbl_month.png", "tables/tbl_dow.png"} <= files and "tables/tbl_regions.png" not in files
    text = _docx_text(tmp_path / "hub/report.docx")
    size = f"조회 기간 합계는 {fmt_level(f.total)}이고, 하루 평균 {fmt_level(f.mean)}입니다."
    assert size + msg.FACT_NOT_PEOPLE_DOC in text and "명입니다" not in text
    peak, low = month_label(f.peak.month), month_label(f.low.month)
    assert f"하루 평균으로 보면 {peak}이 가장 많았고 {low}이 가장 적었습니다." in text
    assert (
        f"가장 적은 달의 {f.peak_ratio:.1f}배입니다" in text
        and f"평일 하루 평균({fmt_level(f.weekday_mean)})" in text
    )
    assert (peak, low) == ("2026년 8월", "2025년 12월")  # 내장 자료의 실제 값 (2026-11-17 확인)


def test_공개_데이터_여러_지역은_지역_비교_표와_지역별_문장이_나온다(hub_two, tmp_path):
    res, _ = finish(hub_two, R, runs_dir=tmp_path, run_id="two")
    files = {p.relative_to(tmp_path / "two").as_posix() for p in res.files}
    assert {"tables/tbl_regions.png", "tables/tbl_month.png", "tables/tbl_dow.png"} <= files
    text = _docx_text(tmp_path / "two/report.docx")
    a, h = hub_two.region_facts
    assert (
        f"가장 많은 달은 애월읍 {month_label(a.peak.month)}, 한림읍 {month_label(h.peak.month)}입니다."
        in text
    )
    assert f"애월읍 {a.weekend_ratio:.2f}배, 한림읍 {h.weekend_ratio:.2f}배" in text


def test_공개_데이터만_추이_그림에_지수_눈금을_단다(hub_one, center_one, tmp_path, monkeypatch):
    seen = []
    real = figures.index_figure

    def spy(*args, **kw):
        seen.append(kw.get("ticks"))
        return real(*args, **kw)

    monkeypatch.setattr(figures, "index_figure", spy)
    finish(hub_one, R, runs_dir=tmp_path, run_id="o")
    finish(center_one, R, runs_dir=tmp_path, run_id="r")
    assert seen == [True, False]
    pts = hub_one.status.index_series
    assert real(pts, "t", "s", ticks=True) != real(pts, "t", "s")  # 눈금이 실제로 그림을 바꿈


# ---------------------------------------------------------------- 센터 데이터: 값이 새지 않음


def _level_strings(a) -> set[str]:
    """이 분석의 수준 값(합계·평균·달 값·날 값)을 글자로 쓸 수 있는 꼴들.
    숫자가 네 자리 이상인 것만 봅니다 (짧은 값은 날짜·순위와 우연히 겹침)."""
    values = []
    for f, s in [(a.facts, a.status), *zip(a.region_facts, (r.status for r in a.regions), strict=False)]:
        values += [f.total, f.mean, *(m.total for m in f.months), *(m.mean for m in f.months)]
        values += [p.value for p in s.level_series]
        values += [v for v in (f.weekday_mean, f.weekend_mean, *(f.dow or ())) if v is not None]
    out = set()
    for v in values:
        out |= {f"{v:,.0f}", f"{v:.0f}", f"{v:,.1f}", f"{v:.1f}", repr(round(v, 4)), fmt_level(v)}
    return {s for s in out if len(re.sub(r"\D", "", s)) >= 4}


@pytest.mark.parametrize("choice", ["A", "B"])
@pytest.mark.parametrize("which", ["center_one", "center_two"])
def test_센터_데이터_보고서와_기록에는_합계_평균_값이_한_글자도_없다(which, choice, tmp_path, request):
    a = request.getfixturevalue(which)
    assert a.grade == "R" and a.facts is not None and a.facts.peak is not None
    res, _ = finish(a, R, bundle_choice=choice, runs_dir=tmp_path, run_id="c")
    assert res.gate.passed and all(c.passed for c in res.gate.checks), res.gate.label
    out = tmp_path / "c"
    files = {p.relative_to(out).as_posix() for p in res.files}
    assert not {"tables/tbl_month.png", "tables/tbl_dow.png", "tables/tbl_regions.png"} & files
    texts = {
        "docx": _docx_text(out / "report.docx"),
        "run.json": (out / "run.json").read_text(encoding="utf-8"),
        "reason": (out / "export_reason.txt").read_text(encoding="utf-8"),
    }
    needles = _level_strings(a)
    assert len(needles) > 10
    for name, text in texts.items():
        leaked = sorted(n for n in needles if n in text)
        assert not leaked, f"{name}에 수준 값이 있음: {leaked[:5]}"
    assert "가장 많" in texts["docx"]  # 달 이름은 나옴


@pytest.mark.parametrize("which", ["center_one", "center_two"])
def test_센터_데이터의_규칙_문장에는_숫자가_없고_PDF와_Word가_같은_글을_쓴다(which, request, tmp_path):
    from oreum.pipeline import limit_lines, target_line
    from oreum.report.render import ReportInput

    a = request.getfixturevalue(which)
    inp = ReportInput(
        run_id="x", question="q", grade=a.grade, dataset_name=a.dataset_name, data_start=a.data_start,
        data_end=a.data_end, revisit_code="0" * 16, status=a.status, regions=a.regions, kind=a.plan.kind,
        summary=target_line(a.plan), limits=limit_lines(a, doc=True), facts=a.facts,
        region_facts=a.region_facts, unit=unit_of(a.plan.metric_id),
    )  # fmt: skip
    facts = fact_texts(inp)
    assert facts and all(nums == [] for _, nums in facts)  # 반출 점검이 볼 숫자 자체가 없음
    blocks = report_blocks(inp, ["본문"], {}, [], "출처")  # docx와 PDF가 함께 쓰는 블록
    body = "\n".join(str(v) for kind, v in blocks if kind != "img")
    assert all(t in body for t, _ in facts)
    assert not [n for n in _level_strings(a) if n in body]


def test_센터_데이터_타일은_달_이름과_많고_적음만_보여_준다(center_one):
    tiles = fact_tiles(center_one.facts, unit_of(center_one.plan.metric_id), "R")
    assert [label for label, _ in tiles] == [msg.FACT_TILE_PEAK, msg.FACT_TILE_LOW]  # 월 단위라 요일 없음
    assert all(re.fullmatch(r"\d{4}년 \d{1,2}월", v) for _, v in tiles)
    daily = status_facts(
        _status(_days(date(2025, 1, 1), date(2025, 1, 31), lambda d: 2 if d.weekday() >= 5 else 1)),
        "D", date(2025, 1, 1), date(2025, 1, 31),
    )  # fmt: skip
    assert fact_tiles(daily, "원", "R") == [(msg.FACT_TILE_DOW, msg.FACT_DOW_WORD["more"])]
    assert (msg.FACT_TILE_DOW, "2.00배") in fact_tiles(daily, "원", "O")


def test_실행_기록의_현황_칸은_예전과_같다(hub_one, tmp_path):
    """더 읽어 낸 값은 기록에 따로 남기지 않음.
    새 수준 칸이 생기면 R등급 기록에서 비우는 것을 잊을 수 있어서입니다."""
    finish(hub_one, R, runs_dir=tmp_path, run_id="k")
    record = json.loads((tmp_path / "k/run.json").read_text(encoding="utf-8"))
    assert set(record["status"]) == {
        "index_series",
        "level_series",
        "yoy",
        "total_growth_pct",
        "partial_growth",
        "rank",
        "base",
    }
    assert "facts" not in record and "region_facts" not in record


@pytest.mark.parametrize("which", ["center_one", "center_two"])
def test_센터_데이터를_AI에_보낼_때도_합계_평균_값이_없다(which, request, tmp_path, monkeypatch):
    """보고서 만들기(finish)가 설명 단계에 실제로 넘기는 값을 가로채 봅니다 (이름표가 아니라 글자로)."""
    from oreum import pipeline
    from oreum.gate import gate_llm

    a = request.getfixturevalue(which)
    seen = []
    real = pipeline.explain

    def spy(client, rules, payload, template, *args, **kw):
        seen.append(payload)
        return real(client, rules, payload, template, *args, **kw)

    monkeypatch.setattr(pipeline, "explain", spy)
    finish(a, R, runs_dir=tmp_path, run_id="p")
    (payload,) = seen
    assert gate_llm(payload).passed
    sent = json.dumps(payload, ensure_ascii=False)
    assert not [n for n in _level_strings(a) if n in sent]


# ---------------------------------------------------------------- 문장 (등급·단위·주기에 따라)


def _inp(f, grade, unit, kind="status"):
    from oreum.report.render import ReportInput

    return ReportInput(
        run_id="x", question="q", grade=grade, dataset_name="d", data_start=date(2025, 1, 1),
        data_end=date(2025, 3, 31), revisit_code="0" * 16, status=_status([]), kind=kind, facts=f, unit=unit,
    )  # fmt: skip


@pytest.fixture(scope="module")
def daily3():
    base = {1: 100, 2: 300, 3: 200}
    pts = _days(date(2025, 1, 1), date(2025, 3, 31), lambda d: base[d.month] * (2 if d.weekday() >= 5 else 1))
    return status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 3, 31))


def test_공개_데이터_문장의_숫자에는_수준_표지가_붙는다(daily3):
    texts = fact_texts(_inp(daily3, "O", "명"))
    assert len(texts) == 3
    kinds = [[n.kind for n in nums] for _, nums in texts]
    assert kinds == [["level", "level"], ["level", "level", "scalar"], ["level", "level", "scalar"]]
    assert "2025년 2월이 가장 많았고 2025년 1월이 가장 적었습니다." in texts[1][0]


def test_센터_데이터_문장은_값_없이_달_이름과_많고_적음만_쓴다(daily3):
    texts = fact_texts(_inp(daily3, "R", "원"))
    assert [t for t, _ in texts] == [
        "하루 평균으로 보면 2025년 2월이 가장 많았고 2025년 1월이 가장 적었습니다.",
        msg.FACT_DOW_WORD_DOC["more"],
    ]
    assert all(nums == [] for _, nums in texts)
    assert not re.search(
        r"\d", "".join(t for t, _ in texts).replace("2025년 2월", "").replace("2025년 1월", "")
    )


def test_단위를_모르는_지표는_합계를_말하지_않고_배수만_쓴다(daily3):
    texts = [t for t, _ in fact_texts(_inp(daily3, "O", None))]
    assert len(texts) == 2 and "조회 기간 합계" not in " ".join(texts)
    assert "가장 많은 달이 가장 적은 달의" in texts[0] and "주말 하루 평균은 평일 하루 평균의" in texts[1]


def test_효과_판정_보고서에는_규칙_문장을_더하지_않는다(daily3):
    assert fact_texts(_inp(daily3, "O", "명", kind="single")) == []
    assert fact_texts(_inp(None, "O", "명")) == []
    assert render._fact_tables(_inp(daily3, "R", "원"), "s") == []


def test_빈_날이_있으면_뺐다고_적는다():
    pts = [p for p in _days(date(2025, 1, 1), date(2025, 1, 31), lambda d: 5) if p[0].day not in (3, 4)]
    f = status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 1, 31))
    assert f.gaps == 2
    text, nums = fact_texts(_inp(f, "O", "명"))[0]
    assert "자료가 없는 2일은 빼고 셌습니다." in text and nums[-1].value == 2


# ---------------------------------------------------------------- 화면


def _screen(a):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "main.py"))
    at.session_state["step"] = "result"
    at.session_state["draft"], at.session_state["check"], at.session_state["analysis"] = a.plan, a.check, a
    at.run(timeout=120)
    assert not at.exception
    return at


def test_공개_데이터_화면에_합계_평균_가장_많은_달_주말_배수_타일이_나온다(hub_one):
    at = _screen(hub_one)
    f = hub_one.facts
    metrics = [(m.label, m.value) for m in at.metric]
    assert metrics[2:] == [
        (msg.FACT_TILE_TOTAL, fmt_level(f.total)),
        (msg.FACT_TILE_MEAN["D"], fmt_level(f.mean)),
        (msg.FACT_TILE_PEAK, month_label(f.peak.month)),
        (msg.FACT_TILE_LOW, month_label(f.low.month)),
        (msg.FACT_TILE_DOW, f"{f.weekend_ratio:.2f}배"),
    ]
    notes = " ".join(c.value for c in at.caption)
    # 풀이는 문장마다 한 줄 (2026-11-17: 한 문단에 붙어 읽기 어려웠음)
    assert all(f"- {msg.md(s)}" in notes for s in msg.sentences(msg.FACT_NOTE_DOW))
    assert msg.sentences(msg.FACT_NOTE_R)[0] not in notes
    assert [e.label for e in at.expander if e.label in (msg.FACT_MONTHS_OPEN, msg.FACT_DOW_OPEN)] == [
        msg.FACT_MONTHS_OPEN, msg.FACT_DOW_OPEN,
    ]  # fmt: skip


def test_센터_데이터_화면에는_값이_없고_까닭을_알린다(center_one):
    at = _screen(center_one)
    shown = " ".join([*(f"{m.label} {m.value}" for m in at.metric), *(c.value for c in at.caption)])
    assert msg.FACT_TILE_PEAK in shown and all(s in shown for s in msg.sentences(msg.FACT_NOTE_R))
    assert msg.FACT_TILE_TOTAL not in [m.label for m in at.metric]
    assert not [n for n in _level_strings(center_one) if n in shown]
    assert msg.FACT_MONTHS_OPEN not in [e.label for e in at.expander]


def test_여러_지역_화면은_지역마다_값을_보여_준다(hub_two):
    at = _screen(hub_two)
    notes = " ".join(c.value for c in at.caption)
    for f in hub_two.region_facts:
        assert f"{msg.FACT_TILE_TOTAL}: **{fmt_level(f.total)}**" in notes
        assert f"{msg.FACT_TILE_PEAK}: **{month_label(f.peak.month)}**" in notes


# ---------------------------------------------------------------- 검토에서 나온 경우 (2026-11-17)


def test_부동소수_오차로는_가장_많은_달이_생기지_않는다():
    """날마다 0.1인 석 달: 달 평균이 오차만큼 달라 «1월이 가장 많았고 2월이 가장 적었습니다»가 나왔음."""
    pts = _days(date(2025, 1, 1), date(2025, 3, 31), lambda d: 0.1)
    f = status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 3, 31))
    assert len(f.months) == 3 and f.peak is None and f.low is None


def test_월_단위_자료는_달_중간에서_시작해도_빈_칸을_더_세지_않는다():
    pts = [(date(2025, m, 1), float(m)) for m in (2, 3, 4, 5, 6)]  # 1월 15일부터 보면 1월 값은 기간 밖
    f = status_facts(_status(pts), "M", date(2025, 1, 15), date(2025, 6, 10))
    assert (f.n, f.gaps) == (5, 0)


def test_달_사이_차이가_작으면_배수_대신_퍼센트로_쓴다():
    """«441,138명과 434,048명으로 1.0배 차이입니다»가 나왔음."""
    base = {1: 1000, 2: 1016, 3: 1008}
    pts = _days(date(2025, 1, 1), date(2025, 3, 31), lambda d: base[d.month])
    f = status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 3, 31))
    text = fact_texts(_inp(f, "O", "명"))[1][0]
    assert "차이는 1.6%입니다" in text and "배" not in text
    assert "두 달의 차이는 1.6%입니다" in fact_texts(_inp(f, "O", None))[0][0]


def test_뺀_달이_있으면_보고서에도_그렇다고_적는다():
    pts = _days(date(2025, 1, 15), date(2025, 6, 10), lambda d: d.month)
    f = status_facts(_status(pts), "D", date(2025, 1, 15), date(2025, 6, 10))
    assert f.months_seen == 6 and len(f.months) == 4
    assert msg.FACT_PEAK_PARTIAL_DOC in fact_texts(_inp(f, "R", "원"))[0][0]
    whole = status_facts(_status(_days(date(2025, 2, 1), date(2025, 5, 31), lambda d: d.month)), "D",
                         date(2025, 2, 1), date(2025, 5, 31))  # fmt: skip
    assert msg.FACT_PEAK_PARTIAL_DOC not in fact_texts(_inp(whole, "R", "원"))[0][0]


def test_거주인구는_기간_합계를_말하지_않고_평균만_말한다(tmp_path):
    """날마다 그곳에 있는 사람 수를 날 수만큼 더한 값을 «기간 합계 …명»이라고 했음."""
    a = analyze(
        *_planned(
            {**HUB, "metric_id": "pop_resident", "targets": _targets(["한림읍"], "2026-01-01", "2026-06-30")}
        ),
        R,
    )
    f = a.facts
    tiles = dict(fact_tiles(f, unit_of("pop_resident"), "O", has_total("pop_resident")))
    assert msg.FACT_TILE_TOTAL not in tiles and tiles[msg.FACT_TILE_MEAN["D"]] == fmt_level(f.mean)
    finish(a, R, runs_dir=tmp_path, run_id="res")
    text = _docx_text(tmp_path / "res/report.docx")
    assert f"조회 기간의 하루 평균은 {fmt_level(f.mean)}입니다.{msg.FACT_NOT_PEOPLE_DOC}" in text
    assert "조회 기간 합계는" not in text and fmt_level(f.total) not in text
    at = _screen(a)
    assert msg.FACT_TILE_TOTAL not in [m.label for m in at.metric]


def _tables(a, tmp_path, monkeypatch):
    """보고서를 만들며 그린 표 (제목 → 칸)."""
    seen = {}
    real = figures.text_table

    def spy(cells, labels, title, source, **kw):
        seen[title] = (labels, cells)
        return real(cells, labels, title, source, **kw)

    monkeypatch.setattr(figures, "text_table", spy)
    res, _ = finish(a, R, runs_dir=tmp_path, run_id="t")
    return seen, {p.relative_to(tmp_path / "t").as_posix() for p in res.files}


def test_빈_날이_있는_지역이_끼어도_합친_줄은_지역_줄의_합이다(tmp_path, monkeypatch):
    """추자면에 빈 날이 있으면 합친 계열은 그날을 통째로 빼서, 합친 줄이 지역 줄의 합보다 작았음."""
    a = analyze(*_planned({**HUB, "targets": _targets(["추자면", "한림읍"], "2025-09-01", "2026-08-31")}), R)
    chuja, hallim = a.region_facts
    assert chuja.gaps > 0 and hallim.gaps == 0  # 이 시험이 보려는 경우가 맞는지
    assert a.facts.total != pytest.approx(chuja.total + hallim.total)
    seen, _ = _tables(a, tmp_path, monkeypatch)
    labels, cells = seen[msg.FACT_TABLE_REGIONS]
    total = labels.index(msg.FACT_COL_TOTAL)
    assert cells[-1][0] == figures.SUM_COLUMN
    assert cells[-1][total] == fmt_level(chuja.total + hallim.total)
    assert cells[-1][total + 1] == fmt_level(chuja.mean + hallim.mean)
    notes = " ".join(c.value for c in _screen(a).caption)
    assert f"추자면 {chuja.gaps}일" in notes and "한림읍 0일" not in notes  # 빈 날은 그 지역 것만 알림


def test_월별_표가_길면_여러_장으로_나눈다(tmp_path, monkeypatch):
    """38달 표 한 장이 PDF 한 쪽을 넘겼음. 24줄씩 나눕니다."""
    a = analyze(*_planned({**HUB, "targets": _targets(["한림읍"], "2023-07-01", "2026-08-31")}), R)
    assert len(a.facts.months) == 38
    seen, files = _tables(a, tmp_path, monkeypatch)
    title = msg.FACT_TABLE_MONTH["D"]
    parts = [msg.FACT_TABLE_PART.format(title=title, i=i, n=2) for i in (1, 2)]
    assert [len(seen[t][1]) for t in parts] == [24, 14] and title not in seen
    assert {"tables/tbl_month.png", "tables/tbl_month_2.png"} <= files
    assert msg.FILE_KIND["tbl_month_2"]  # 화면 «만든 파일»에 이름이 있음


def test_센터_데이터_여러_지역도_요일은_값_없이_말로_적는다():
    """지역이 하나면 «주말이 평일보다 많았습니다»가 나오는데, 여럿이면 보고서에 요일 문장이 없었음."""
    from oreum.schema.results import RegionStatus

    def facts(weekend):
        pts = _days(date(2025, 1, 1), date(2025, 3, 31), lambda d: weekend if d.weekday() >= 5 else 100)
        return status_facts(_status(pts), "D", date(2025, 1, 1), date(2025, 3, 31))

    inp = _inp(facts(150), "R", "원")
    inp.regions = [
        RegionStatus(emd_cd=c, emd_nm=n, status=_status([])) for c, n in (("1", "애월읍"), ("2", "한림읍"))
    ]
    inp.region_facts = [facts(150), facts(100)]
    texts = fact_texts(inp)
    assert ("주말과 평일 비교: 애월읍 주말이 많음, 한림읍 비슷함.", []) in texts
    assert all(nums == [] for _, nums in texts)


def test_통째로_없는_달이_있으면_달_비교_문장에_알린다():
    """받지 못한 센터 파일이 있으면 있는 달끼리만 비교하는데, 그 사실이 문장에 없었음 (2026-11-17 확인)."""
    pts = [(date(2025, m, 1), float(v)) for m, v in [(1, 5), (2, 9), (4, 3), (5, 6), (6, 7)]]  # 3월 없음
    f = status_facts(_status(pts), "M", date(2025, 1, 1), date(2025, 6, 30))
    assert f.gaps == 1
    want = "2025년 2월이 가장 많았고 2025년 4월이 가장 적었습니다." + msg.FACT_PEAK_GAPS_DOC
    assert fact_texts(_inp(f, "R", "원")) == [(want, [])]


def test_풀이_글은_문장마다_한_줄이고_변화가_없는_증감률은_거의_같다고_말한다():
    """타일 풀이·한계·그림 풀이가 한 문단에 붙어 읽기 어려웠고, 변화가 없으면 «+0.0%»,
    «0.0% 늘었습니다»로 나왔음 (2026-11-17 사용자가 패키지 2.9를 시험하며 제보)."""
    text = msg.bullets("가는 2024.11.28~12.1이에요. 나는 1.5배예요.", "다예요.")
    assert text.split(chr(10)) == [r"- 가는 2024.11.28\~12.1이에요.", "- 나는 1.5배예요.", "- 다예요."]
    kept = msg.bullets("한계 하나입니다. 둘째 문장입니다.", "한계 둘입니다.", split=False)
    assert kept.count("- ") == 2 and "둘째 문장입니다." in kept.split(chr(10))[1]
    assert msg.signed(0.04) == msg.signed(-0.04) == "0.0% (거의 같음)"
    assert (msg.signed(0.06), msg.signed(-3.21)) == ("+0.1%", "-3.2%")
    assert (msg.way(0.01), msg.way(2.0), msg.way(-2.0)) == ("차이로 거의 같았", "늘었", "줄었")
