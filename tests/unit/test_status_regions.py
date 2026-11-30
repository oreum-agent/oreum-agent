"""지역이 여럿인 현황은 지역마다 나란히 (2026-11-16).

«카페 창업하려는데 애월이 좋을까 한림이 좋을까» → 현황 계획(애월읍·한림읍)이 두 지역을 더해 한 선·한 숫자
(«전년 같은 기간 대비 +1.3%», 순위 없음)만 냈음. 이제 합친 값은 그대로 두고 지역마다 전년 대비·순위·지수를
따로 내어 화면·한눈에 보기·보고서·그림·AI 설명이 지역별로 나옵니다. 지역이 하나인 현황과 효과 판정은 그대로.
"""

import json
from datetime import date
from types import SimpleNamespace as NS

import pytest
from docx import Document

from oreum.analysis.status import compute_status
from oreum.config import ROOT, SYNTHETIC_DIR
from oreum.data import refs
from oreum.pipeline import analyze, draft_from_revisit, finish, limit_lines, load_panel, revisit_plan
from oreum.plan.check import plan_check
from oreum.plan.form import draft_from_form
from oreum.report import figures
from oreum.report import messages as msg
from oreum.report.render import glance_lines
from oreum.report.revisit import decode, encode
from oreum.rules import default_rules

R = default_rules()
TODAY = date(2026, 11, 16)
AEWOL, HALLIM = refs.emd_code("애월읍"), refs.emd_code("한림읍")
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


@pytest.fixture(scope="module")
def two():
    """애월읍·한림읍 2025-09-01~2026-08-31 내장 내국인 유동인구 (문제를 재현한 계획)."""
    return analyze(
        *_planned({**HUB, "targets": _targets(["애월읍", "한림읍"], "2025-09-01", "2026-08-31")}), R
    )


@pytest.fixture(scope="module")
def center_two():
    """가상 센터(반출 불가 등급) 포스 매출, 애월읍·한림읍 2025 상반기 (포스 자료는 2025-10에서 끝남)."""
    from oreum.data.ingest import profile_csv

    d, c = _planned({**CENTER, "targets": _targets(["애월읍", "한림읍"], "2025-01-01", "2025-06-30")})
    return analyze(d, c, R, manifest=profile_csv(SYNTHETIC_DIR / "center" / "1-19", d, c))


def _docx_text(path) -> str:
    doc = Document(path)
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    return "\n".join([*(p.text for p in doc.paragraphs), *cells])


# ---------------------------------------------------------------- 계산


def test_지역마다_따로_계산하고_합친_값은_그대로_둔다(two):
    panel, _ = load_panel(two.plan, two.check, R)
    start, end = date(2025, 9, 1), date(2026, 8, 31)
    assert two.status == compute_status(panel, [AEWOL, HALLIM], start, end)  # 합친 값은 예전 그대로
    assert two.status.rank is None and two.status.total_growth_pct is not None
    assert [r.emd_nm for r in two.regions] == ["애월읍", "한림읍"]
    for r, code in zip(two.regions, [AEWOL, HALLIM], strict=True):
        assert r.status == compute_status(panel, [code], start, end)  # 계산식은 지역 하나일 때와 같음
        assert (
            r.status.total_growth_pct is not None and r.status.rank.of == two.regions[0].status.rank.of >= 41
        )
        assert len(r.status.index_series) == 365
    assert two.regions[0].status.rank.value != two.regions[1].status.rank.value


def test_지역이_하나이거나_효과_판정이면_지역별_결과가_없다():
    one = analyze(*_planned({**HUB, "targets": _targets(["성산읍"], "2026-01-01", "2026-06-30")}), R)
    assert one.regions == [] and one.status.rank is not None
    multi = {**HUB, "kind": "multi", "rain_use": True,
             "targets": _targets(["대정읍", "안덕면"], "2024-11-28", "2024-12-01")}  # fmt: skip
    assert analyze(*_planned(multi), R).regions == []


def test_빈_날이_있는_지역만_전년_대비가_없고_까닭이_붙는다():
    """2025-03-09는 추자면의 한 칸이 빠진 날. 추자면만 «없음», 애월읍은 전년 대비가 나옴."""
    from oreum.pipeline import no_yoy_reason

    a = analyze(*_planned({**HUB, "targets": _targets(["추자면", "애월읍"], "2025-03-01", "2025-03-31")}), R)
    chuja, aewol = a.regions
    assert chuja.status.total_growth_pct is None and chuja.no_yoy_gap
    assert aewol.status.total_growth_pct is not None and not aewol.no_yoy_gap
    why = no_yoy_reason(a, gap=["추자면"])
    assert why == msg.STATUS_NO_YOY_GAP.format(emds="추자면") and why in limit_lines(a)
    rows = {k: t for k, t, _ in glance_lines(target="…", kind="status", status=a.status, regions=a.regions)}
    assert rows[msg.GLANCE_RESULT].startswith(f"추자면 {msg.GLANCE_REGION_NO_GROWTH}")
    assert (
        f"애월읍 {msg.GLANCE_REGION_GROWTH.format(pct=msg.signed(aewol.status.total_growth_pct))}"
        in rows[msg.GLANCE_RESULT]
    )


def test_보는_기간이_짧으면_지역별_선도_앞_자료까지_그린다():
    d, c = _planned({**CENTER, "targets": _targets(["애월읍", "한림읍"], "2025-06-01", "2025-06-30")})
    from oreum.data.ingest import profile_csv

    a = analyze(d, c, R, manifest=profile_csv(SYNTHETIC_DIR / "center" / "1-19", d, c))
    assert a.wide_index and all(len(r.wide_index) == len(a.wide_index) for r in a.regions)


# ---------------------------------------------------------------- 한눈에 보기


def test_한눈에_보기의_결과_줄이_지역별로_나오고_화면과_보고서가_같다(two):
    kw = {"target": "…", "kind": "status", "status": two.status, "regions": two.regions}
    screen = {k: t for k, t, _ in glance_lines(**kw)}[msg.GLANCE_RESULT]
    paper = {k: t for k, t, _ in glance_lines(**kw, doc=True)}[msg.GLANCE_RESULT]
    a, h = (r.status for r in two.regions)
    assert (
        screen
        == paper
        == (
            f"애월읍 전년 대비 {a.total_growth_pct:+.1f}%, {a.rank.of}곳 중 {a.rank.value}위"
            f" / 한림읍 전년 대비 {h.total_growth_pct:+.1f}%, {h.rank.of}곳 중 {h.rank.value}위"
        )
    )
    one = glance_lines(target="…", kind="status", status=two.regions[0].status)  # 지역 하나는 예전 꼴
    assert {k: t for k, t, _ in one}[msg.GLANCE_RESULT] == (
        f"전년 같은 기간 대비 {a.total_growth_pct:+.1f}%, {a.rank.of}곳 중 {a.rank.value}위"
    )


# ---------------------------------------------------------------- 그림


def _axes_of(make):
    """그림 함수가 그린 축을 닫히기 전에 들여다봅니다."""
    import matplotlib.pyplot as plt

    seen, real = {}, plt.close

    def keep(fig=None):
        ax = fig.axes[0]
        seen["lines"] = [(ln.get_label(), ln.get_color()) for ln in ax.get_lines()]
        seen["legend"] = [t.get_text() for t in ax.get_legend().get_texts()] if ax.get_legend() else []
        seen["bars"] = len(ax.patches)
        seen["ylabel"] = ax.get_ylabel()
        seen["cells"] = [c.get_text().get_text() for tb in ax.tables for c in tb.get_celld().values()]
        real(fig)

    plt.close = keep
    try:
        out = make()
    finally:
        plt.close = real
    return out, seen


def test_추이_그림은_지역마다_선_하나씩_초록이_아닌_색으로_그린다(two):
    series = [(r.emd_nm, r.status.index_series) for r in two.regions]
    png, seen = _axes_of(lambda: figures.index_figure(two.status.index_series, "t", "출처", regions=series))
    assert png[:4] == b"\x89PNG"
    drawn = [(label, color) for label, color in seen["lines"] if label in ("애월읍", "한림읍")]
    assert [label for label, _ in drawn] == ["애월읍", "한림읍"] == seen["legend"]
    colors = [color for _, color in drawn]
    assert len(set(colors)) == 2 and figures.ACCENT not in colors and "지역마다" in seen["ylabel"]
    assert len(figures.REGION_COLORS) == 4 == len(set(figures.REGION_COLORS))  # 계획의 지역 수 상한(4곳)
    _, single = _axes_of(lambda: figures.index_figure(two.status.index_series, "t", "출처"))
    assert single["legend"] == [] and "지역마다" not in single["ylabel"]  # 지역 하나는 예전 그림 그대로


def test_전년_대비_표와_수준_그림도_지역별로_나온다(center_two):
    names = [r.emd_nm for r in center_two.regions]
    yoy = [(r.emd_nm, r.status.yoy) for r in center_two.regions]
    _, seen = _axes_of(lambda: figures.growth_table(center_two.status.yoy, "t", "출처", regions=yoy))
    assert all(n in seen["cells"] for n in names) and "2025-01" in seen["cells"]
    levels = [(r.emd_nm, r.status.level_series) for r in center_two.regions]
    (png, drawn_min), seen = _axes_of(
        lambda: figures.level_figure(
            center_two.status.level_series, "t", "출처", min_cell=10, small_label="10 미만", regions=levels
        )
    )
    assert png[:4] == b"\x89PNG" and drawn_min is not None and drawn_min >= 10
    assert seen["bars"] == 12 and seen["legend"] == names  # 6개월 × 2곳


# ---------------------------------------------------------------- 보고서·반출 점검


def test_허브_보고서의_결과_문장_그림_표가_지역별이고_합친_값도_남는다(two, tmp_path):
    res, _ = finish(two, R, runs_dir=tmp_path, run_id="hub")
    assert res.gate.passed and res.explanation.source == "template"
    files = {p.relative_to(tmp_path / "hub").as_posix() for p in res.files}
    assert {"figures/fig_index.png", "figures/fig_level.png", "tables/tbl_yoy.png", "report.docx"} <= files
    text = _docx_text(tmp_path / "hub/report.docx")
    a, h = (r.status for r in two.regions)
    assert f"애월읍은 전년 같은 기간보다 {abs(a.total_growth_pct):.1f}%" in text
    assert f"한림읍은 전년 같은 기간보다 {abs(h.total_growth_pct):.1f}%" in text
    assert (
        f"{a.rank.of}곳 가운데 {a.rank.value}위" in text and f"{h.rank.of}곳 가운데 {h.rank.value}위" in text
    )
    assert f"{abs(two.status.total_growth_pct):.1f}%" in text  # 합친 값(예전 보고서의 숫자)
    assert msg.TREND_REGIONS_SIZE_DOC in text
    record = json.loads((tmp_path / "hub/run.json").read_text(encoding="utf-8"))
    assert record["status"]["total_growth_pct"] == two.status.total_growth_pct
    by = record["status_by_region"]
    assert [r["emd_nm"] for r in by] == ["애월읍", "한림읍"]
    assert (
        by[0]["status"]["rank"] == {"value": a.rank.value, "of": a.rank.of}
        and by[0]["status"]["index_series"]
    )


@pytest.mark.parametrize("choice", ["A", "B"])
def test_센터_데이터도_지역별로_내고_반출_점검을_통과한다(center_two, choice, tmp_path):
    """반출 불가 등급: 수준 값은 그림 안에서만, 증감률 표와 수준 그림은 한 묶음에 없음, 기록에 계열 없음."""
    res, _ = finish(center_two, R, bundle_choice=choice, runs_dir=tmp_path, run_id="c")
    assert res.gate.passed and all(c.passed for c in res.gate.checks), res.gate.label
    files = {p.relative_to(tmp_path / "c").as_posix() for p in res.files}
    want = {"figures/fig_index.png", "tables/tbl_yoy.png"} if choice == "A" else {"figures/fig_level.png"}
    assert want <= files and len({"tables/tbl_yoy.png", "figures/fig_level.png"} & files) == 1
    assert not any(n.kind in {"level", "count"} for n in res.explanation.numbers)
    assert "애월읍은" in _docx_text(tmp_path / "c/report.docx")
    record = json.loads((tmp_path / "c/run.json").read_text(encoding="utf-8"))
    for r in record["status_by_region"]:
        assert r["status"]["level_series"] == [] and r["status"]["index_series"] == []
        assert r["status"]["rank"]["of"] == 41


def test_지역이_하나면_실행_기록에_지역별_칸이_생기지_않는다(tmp_path):
    one = analyze(*_planned({**HUB, "targets": _targets(["성산읍"], "2026-01-01", "2026-06-30")}), R)
    finish(one, R, runs_dir=tmp_path, run_id="one")
    assert "status_by_region" not in json.loads((tmp_path / "one/run.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- AI 설명


def _reply(answer, detail=""):
    text = json.dumps({"answer": answer, "detail": detail}, ensure_ascii=False)
    return NS(content=[NS(type="text", text=text)], stop_reason="end_turn",
              usage=NS(input_tokens=50, output_tokens=30))  # fmt: skip


class Fake:
    def __init__(self, *responses):
        self.responses, self.requests, self.messages = list(responses), [], self

    def create(self, **kw):
        self.requests.append(kw)
        return self.responses.pop(0)


def test_AI에_보내는_값과_빈칸에_지역별_값이_있고_지역별_문장을_받는다(two):
    from oreum.gate import gate_llm
    from oreum.llm.explain import Explanation, build_payload, explain, slots

    payload = build_payload("(폼 입력)", status=two.status, regions=two.regions)
    a, h = (r.status for r in two.regions)
    assert gate_llm(payload).passed
    assert payload["status"]["total_growth_pct"] == two.status.total_growth_pct
    assert payload["status"]["by_region"] == [
        {
            "emd_nm": "애월읍",
            "total_growth_pct": a.total_growth_pct,
            "rank": {"value": a.rank.value, "of": a.rank.of},
        },
        {
            "emd_nm": "한림읍",
            "total_growth_pct": h.total_growth_pct,
            "rank": {"value": h.rank.value, "of": h.rank.of},
        },
    ]  # 지역 이름·전년 대비·순위만 (계열 없음)
    got = slots(payload)
    assert got["region_a"][0] == "애월읍" and got["region_b"][0] == "한림읍"
    assert got["growth_a"][0] == f"{abs(a.total_growth_pct):.1f}%"
    assert got["rank_b"][0] == f"{h.rank.of}곳 가운데 {h.rank.value}위"
    assert got["growth"][0] == f"{abs(two.status.total_growth_pct):.1f}%"  # 합친 값의 빈칸은 그대로
    answer = "{region_a}은 전년 같은 기간보다 {growth_a} {growth_direction_a}고 {rank_a}입니다."
    detail = "{region_b}은 {growth_b} {growth_direction_b}고 {rank_b}입니다."
    client = Fake(_reply(answer, detail))
    ex = explain(client, R, payload, Explanation("틀", "", [], [], "template"))
    assert ex.source == "llm" and ex.answer.startswith("애월읍은 전년 같은 기간보다 ")
    assert f"{h.rank.of}곳 가운데 {h.rank.value}위입니다." in ex.detail and "{" not in ex.answer + ex.detail
    assert {n.kind for n in ex.numbers} == {"growth", "rank", "scalar"}
    sent = client.requests[0]["messages"][0]["content"]
    assert "{growth_a}" in sent and "애월읍" in sent and "by_region" in sent
    one = build_payload("q", status=a)  # 지역 하나: 보내는 값과 빈칸이 예전 그대로
    assert "by_region" not in one["status"] and not any(k.endswith("_a") for k in slots(one))


def test_AI를_못_쓰면_틀_문장이_지역별로_나온다(two, tmp_path):
    res, _ = finish(two, R, runs_dir=tmp_path, run_id="t", client=None)
    ex = res.explanation
    assert ex.source == "template" and "애월읍은" in ex.answer and "한림읍은" in ex.answer
    assert ex.detail.startswith("2곳을 합치면 전년 같은 기간보다 ")


# ---------------------------------------------------------------- 재방문 코드


def test_재방문_코드로_불러와도_같은_지역별_결과가_나온다(two):
    code = encode(revisit_plan(two.plan, R))
    back = draft_from_revisit(decode(code))
    assert [t.emd_nm for t in back.targets] == [
        "애월읍",
        "한림읍",
    ] and back.fetch_range == two.plan.fetch_range
    again = analyze(back, plan_check(back, R, today=TODAY), R)
    assert again.regions == two.regions and again.status == two.status


# ---------------------------------------------------------------- 화면


def _screen(a):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "main.py"))
    at.session_state["step"] = "result"
    at.session_state["draft"], at.session_state["check"], at.session_state["analysis"] = a.plan, a.check, a
    at.run(timeout=120)
    assert not at.exception
    return at


def test_화면_카드에_지역마다_전년_대비와_순위가_나란히_나온다(two):
    at = _screen(two)
    a, h = (r.status for r in two.regions)
    metrics = [(m.label, m.value) for m in at.metric]
    rank = msg.STATUS_RANK.format(of=a.rank.of)
    assert metrics == [
        (msg.STATUS_GROWTH, f"{a.total_growth_pct:+.1f}%"), (rank, f"{a.rank.value}위"),
        (msg.STATUS_GROWTH, f"{h.total_growth_pct:+.1f}%"), (rank, f"{h.rank.value}위"),
    ]  # fmt: skip
    marks = " ".join(m.value for m in at.markdown)
    assert "애월읍</b>" in marks and "한림읍</b>" in marks
    assert all(c in marks for c in figures.REGION_COLORS[:2])  # 이름 옆 점이 그림의 선 색과 같음
    notes = " ".join(c.value for c in at.caption)
    assert msg.STATUS_REGIONS_SUM.format(n=2, pct=msg.signed(two.status.total_growth_pct)) in notes
    want = msg.sentences(msg.TREND_NOTE_REGIONS.format(target="애월읍, 한림읍"))
    assert all(msg.md(s) in notes for s in want)
    size = msg.sentences(msg.TREND_REGIONS_SIZE)
    assert all(x in notes for x in size) and "비교할 수 없어요" in msg.TREND_REGIONS_SIZE
    assert msg.TREND_NOTE_TARGET.split("(")[0] not in notes  # «진한 선은 대상 지역…»은 한 선일 때의 말
    glance = next(m.value for m in at.markdown if msg.GLANCE_TITLE in m.value)
    assert f"애월읍 전년 대비 {a.total_growth_pct:+.1f}%" in glance and "한림읍 전년 대비" in glance


def test_지역이_하나인_현황_화면의_앞_두_타일은_예전_그대로다():
    """뒤에는 더 읽어 낸 값(합계·평균·가장 많은 달 …) 타일이 이어짐 (2026-11-17, test_status_facts.py)."""
    one = analyze(*_planned({**HUB, "targets": _targets(["성산읍"], "2026-01-01", "2026-06-30")}), R)
    at = _screen(one)
    s = one.status
    assert [(m.label, m.value) for m in at.metric][:2] == [
        ("전년 같은 기간 대비", msg.signed(s.total_growth_pct)),
        (msg.STATUS_RANK.format(of=s.rank.of), f"{s.rank.value}위"),
    ]
    notes = " ".join(c.value for c in at.caption)
    assert msg.TREND_NOTE_TARGET.format(target="성산읍") in notes
    assert msg.sentences(msg.TREND_REGIONS_SIZE)[0] not in notes


def test_새_문구는_비교라고_쓰고_지역_수_상한은_계획과_같다():
    from oreum.schema.common import MAX_TARGETS

    new = [
        v for k, v in vars(msg).items()
        if k.startswith(("GLANCE_REGION", "STATUS_REGION", "REGION_TEXT", "REGIONS_SUM", "TREND_NOTE_REGIONS",
                         "TREND_REGIONS"))
    ]  # fmt: skip
    assert len(new) >= 14 and not any(w in v for v in new for w in ("견주", "견준", "견줄"))
    assert len(figures.REGION_COLORS) == MAX_TARGETS
