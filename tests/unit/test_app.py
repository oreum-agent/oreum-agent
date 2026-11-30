import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from oreum.report import messages as msg

MAIN = Path(__file__).resolve().parents[2] / "app" / "main.py"


def _said(text: str, notes: str) -> bool:
    """풀이 글은 문장마다 한 줄로 나감 (msg.bullets, 2026-11-17): 문장이 모두 화면에 있는지 봄."""
    return all(msg.md(part) in notes for part in msg.sentences(text))


def _app() -> AppTest:
    """묻기 화면부터 여는 앱. 실제로는 소개 화면이 먼저 나옴 (소개 시험만 AppTest를 그대로 씀)."""
    at = AppTest.from_file(str(MAIN))
    at.session_state["step"] = "ask"
    return at


def test_첫_화면이_오류_없이_뜬다():
    at = _app().run(timeout=30)
    assert not at.exception
    assert any(msg.APP_TITLE in m.value for m in at.markdown)  # 머리글은 로고 칸과 함께 HTML로


def test_다_그렸음_표시가_맨_위에_있어_오래_도는_동안에도_가림막이_덮지_않는다():
    """첫 실행에 반쯤 그린 화면(빈 회색 박스)이 버그처럼 보였음 (2026-11-10). 표시를 맨 끝에 두었더니
    분석·AI 계획·보고서가 화면 가운데서 도는 동안(분석 6초) 표시가 없어 가림막이 진행 상자를 덮었음 →
    CSS 바로 다음, 머리글보다 앞에 그림 (가림막은 packaging/first_load.css, test_packaging에서 확인)."""
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    at = _app().run(timeout=30)
    assert not at.exception
    values = [m.value for m in at.main.markdown]
    assert values.index(ui.READY) == 1  # 0번은 CSS
    # 로고는 사이드바로 옮겼으므로(2026-11-15) 본문의 첫 줄인 단계 막대보다 앞인지 봄
    assert values.index(ui.READY) < next(i for i, v in enumerate(values) if 'class="or-steps"' in v)
    assert any('class="or-head"' in m.value for m in at.sidebar.markdown)
    assert values.count(ui.READY) == 1


def test_막힘_안내는_굵은_제목과_문장마다_한_줄():
    """«진행할 수 없습니다: 이유. 허브 사정. 할 수 있는 일…»이 한 덩어리라 읽기 힘들었음 (2026-11-10)."""
    body = "사건 기간이 내장 데이터(2023-11-01~2025-02-20) 밖입니다. 내일 다시 하세요. 또는 줄이세요."
    text = msg.problem(body)
    rows = text.split(msg.LINE_BREAK)
    assert rows[0] == f"**{msg.ERROR_TITLE}**" and len(rows) == 4
    assert rows[1].endswith("밖입니다.") and r"\~" in rows[1]  # «~»는 글자 그대로 (취소선 막기)
    assert "1,000회" in msg.lines("한도(1,000회)를 넘습니다.")  # 숫자의 쉼표·마침표에서 끊지 않음


def test_사용법은_첫_화면에_없고_머리글_버튼을_누르면_팝업으로():
    """예전엔 첫 화면에 늘 떠 있어 질문 칸이 아래로 밀렸음 (2026-11-10)."""
    step = msg.INTRO_STEPS[0][1]
    at = _app().run(timeout=30)
    assert not any(step in m.value for m in at.markdown)
    at.button(key="help").click().run(timeout=30)
    assert not at.exception and any(step in m.value for m in at.markdown)
    at.button(key="intro_ok").click().run(timeout=30)
    assert not at.exception and not any(step in m.value for m in at.markdown)


def test_폼으로_계획을_세우고_가상_데이터로_판정까지():
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.exception and at.subheader[0].value == msg.REVIEW_TITLE
    # 받을 센터 파일이 없으면 «② 받기»를 거치지 않고 바로 분석 (2026-11-05 화면 점검 C19)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert not at.exception and at.session_state.step == "result"
    shown = " ".join(m.value for m in at.markdown)
    assert any(short in shown for short in msg.VERDICT_SHORT.values())
    # 결론 줄은 배지와 같은 말 대신 «…% 많았습니다» (판단 불가만 배지 문구) — 2026-11-06 디자인 점검
    headline = [h.split("{")[0] for h in (msg.VERDICT_HEADLINE, msg.VERDICT_HEADLINE_NONE)]
    assert any(h in shown for h in headline) or msg.VERDICT_BADGE["undecidable"][1] in shown
    # 숫자마다 무엇을 어떻게 잰 것인지 풀이가 보임 (물음표 풍선·«p = …»만으로는 알 수 없었음, 2026-11-13)
    effect = at.session_state.analysis.effect
    if effect.verdict != "undecidable":
        notes = " ".join(c.value for c in at.caption)
        assert _said(msg.STRIP_NOTE[effect.route].format(n=effect.n_placebo), notes)
        assert msg.TILE_CHANCE_NOTE.split("{")[0] in notes and "방문인구" in notes
        assert all(c.emd_nm in notes for c in effect.comparison)  # 비교 지역 이름이 풍선 밖에도
    assert "p = " not in shown and msg.DETAIL_P[0] in shown and msg.DETAIL_P[1] in shown


def test_가짜_사건_풀이는_비교_방식마다_있다():
    """회색 점은 지역 비교면 «다른 지역», 시기 비교면 «다른 시기»라 풀이가 방식마다 달라야 함.
    전에는 모두 «행사가 없던 때»라고 했음 (2026-11-13)."""
    assert set(msg.STRIP_NOTE) == set(msg.ROUTE_TEXT)
    assert "다른 지역" in msg.STRIP_NOTE["spatial"] and "다른 시기" in msg.STRIP_NOTE["temporal"]


def test_점_그림의_점마다_어느_지역인지와_숫자가_달려_있다():
    """회색 점이 어느 지역인지, 얼마나 벌어졌는지 화면에서 알 수 없었음 (2026-11-13 사용자 제보)."""
    from oreum.data import refs

    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    e = at.session_state.analysis.effect
    assert len(e.placebo_labels) == len(e.placebo_pct) == len(e.placebo_z) == e.n_placebo
    svg = next(m.value for m in at.markdown if "<svg" in m.value and "or-dot" in m.value)
    assert svg.count("<title>") == e.n_placebo + 1  # 회색 점마다 + 실제 사건
    names = dict(zip(refs.emd()["emd_cd"].astype(str), refs.emd()["emd_nm"], strict=True))
    first = msg.STRIP_TIP.format(who=names[e.placebo_labels[0]], pct=e.placebo_pct[0], z=e.placebo_z[0])
    assert first in svg
    target = at.session_state.analysis.plan.targets[0].emd_nm
    assert msg.STRIP_TIP.format(who=msg.STRIP_TIP_REAL.format(target=target), pct=e.effect_pct, z=e.z) in svg
    notes = " ".join(c.value for c in at.caption)
    assert msg.STRIP_NOTE_AXIS in notes and msg.STRIP_NOTE_HOVER in notes
    assert "placebo_labels" not in e.model_dump_json() and "placebo_pct" not in e.model_dump_json()


def test_추이_그림_아래에_지수가_무엇인지와_이번_대상이_적힌다():
    """«추이 (지수)»와 선 색 설명만으로는 무슨 지수인지 알 수 없었음 (2026-11-13)."""
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    a = at.session_state.analysis
    notes = " ".join(c.value for c in at.caption)
    assert a.plan.targets[0].emd_nm in notes and str(a.event[0]) in notes  # 노란 띠가 며칠인지
    # 한 사건의 효과 판정은 판정이 잰 것을 그대로 그림: 사건 직전 = 100, 아래 칸은 차이 % (2026-11-13)
    assert a.event_path and _said(msg.TREND_NOTE_PATH, notes) and _said(msg.TREND_NOTE_GAP, notes)
    assert (
        msg.sentences(msg.TREND_NOTE_INDEX)[1] not in notes
    )  # «조회 기간 평균 = 100» 설명은 이 그림에 맞지 않음
    inside = [g for d, _, _, g in a.event_path if a.event[0] <= d <= a.event[1]]
    assert sum(inside) / len(inside) == pytest.approx(a.effect.effect_pct, abs=1e-3)
    assert a.event_path[-1][0] <= a.event[1] + timedelta(days=14)


def test_현황_추이_그림에는_지수_설명이_그대로_있다():
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert not at.exception and at.session_state.analysis.event_path is None
    assert _said(msg.TREND_NOTE_INDEX, " ".join(c.value for c in at.caption))


def test_결과_화면_맨_위에_무엇을_분석했는지_적힌다():
    """결론 «사건 기간에 비교 지역보다 N% 많았습니다»에 지역·지표·날짜가 없어 무엇이 많았다는 것인지
    읽히지 않았음. «사건»이 무엇인지도 결과 화면에 없었음 (2026-11-13 사용자 제보)."""
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert not at.exception
    plan = at.session_state.analysis.plan
    marks = [m.value for m in at.markdown]
    asked = next(i for i, m in enumerate(marks) if msg.CARD_ASKED in m)
    assert asked < next(i for i, m in enumerate(marks) if msg.CARD_RESULT in m)  # 판정 카드보다 위
    # 대상·방법은 «한눈에 보기» 줄에 (2026-11-15: 캡션 한 덩어리에서 라벨 붙은 줄로)
    glance = next(m for m in marks if msg.GLANCE_TITLE in m)
    t = plan.targets[0]
    assert t.emd_nm in glance and str(t.start) in glance and msg.CARD_PLAN_WHEN_EFFECT in glance
    from oreum.spec import metric_label

    assert metric_label(plan.dataset_ids[0], plan.metric_id) in glance
    assert msg.KIND_TEXT[plan.kind] in glance
    assert msg.ASKED_EVENT in " ".join(c.value for c in at.caption)


def test_현황만_볼_때는_사건_풀이가_없다():
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert not at.exception
    notes = " ".join(c.value for c in at.caption)
    assert any(msg.CARD_ASKED in m.value for m in at.markdown)
    glance = next(m.value for m in at.markdown if msg.GLANCE_TITLE in m.value)
    assert msg.CARD_PLAN_WHEN_STATUS in glance and msg.ASKED_EVENT not in notes


def _result_screen(kind: str | None = None):
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    if kind:
        at.radio(key="f_kind").set_value(kind).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert not at.exception
    return at, [m.value for m in at.markdown]


def _section_titles(marks: list[str]) -> list[str]:
    names = (msg.SECTION_RESULT, msg.SECTION_EVIDENCE, msg.SECTION_LIMITS, msg.SECTION_TAKE)
    return [n for m in marks if "border-radius:5px" in m for n in names if f">{n}</span>" in m]


def test_결과_화면_맨_위_한눈에_보기에_대상_방법_결과_주의가_있다():
    """카드가 길게 이어져 결론·방법·주의할 점을 한 번에 볼 자리가 없었음 (2026-11-15)."""
    at, marks = _result_screen()
    glance = next(m for m in marks if msg.GLANCE_TITLE in m)
    labels = (msg.GLANCE_TARGET, msg.GLANCE_HOW, msg.GLANCE_RESULT, msg.GLANCE_CAUTION)
    assert [glance.index(f">{x}</span>") for x in labels] == sorted(
        glance.index(f">{x}</span>") for x in labels
    )
    effect = at.session_state.analysis.effect
    assert msg.VERDICT_SHORT[effect.verdict] in glance and msg.CHECK_LINE_ROUTE[effect.route] in glance
    assert "p = " not in glance and "word-break:keep-all" in glance
    # 줄 끝의 표시는 실제 구획 이름과 같음 (이름이 어긋나면 가리키는 곳이 없음)
    assert msg.SECTION_LABEL.format(no=1, name=msg.SECTION_RESULT) in glance
    assert msg.SECTION_LABEL.format(no=2, name=msg.SECTION_EVIDENCE) in glance


def test_한눈에_보기의_주의_줄은_걸린_것이_있을_때와_없을_때가_다르다():
    from types import SimpleNamespace

    from oreum.report.render import DOWNGRADE_KO, caution_line, cautions

    none = msg.GLANCE_NO_CAUTION + msg.GLANCE_LIMITS_BELOW  # 한계 구획이 있을 때 (없을 때는 test_report)
    assert cautions(None) == [] and caution_line(None) == none
    clean = SimpleNamespace(downgrades=["TEMPORAL_CAP"], limitations=[])  # 상한은 한계 문장으로 따로 옴
    assert caution_line(clean) == none
    hit = SimpleNamespace(downgrades=["RAIN_SHRINK"], limitations=["가", "나"])
    assert cautions(hit) == [DOWNGRADE_KO["RAIN_SHRINK"], "가", "나"]
    assert caution_line(hit) == DOWNGRADE_KO["RAIN_SHRINK"] + msg.GLANCE_CAUTION_MORE.format(n=2)
    assert caution_line(SimpleNamespace(downgrades=[], limitations=["가"])) == "가"


def test_결과_화면은_번호_붙은_구획으로_나뉜다():
    """효과 판정은 결과·근거·한계·보고서와 반출, 현황만 볼 때는 «근거» 없이 번호를 당김 (2026-11-15)."""
    _, marks = _result_screen()
    names = (msg.SECTION_RESULT, msg.SECTION_EVIDENCE, msg.SECTION_LIMITS, msg.SECTION_TAKE)
    assert _section_titles(marks) == list(names)
    heads = [m for m in marks if "border-radius:5px" in m]
    assert [">01<" in heads[0], ">02<" in heads[1], ">03<" in heads[2], ">04<" in heads[3]] == [True] * 4
    result_at = next(i for i, m in enumerate(marks) if m is heads[0])
    assert result_at < next(i for i, m in enumerate(marks) if msg.CARD_RESULT in m)
    _, marks = _result_screen("status")
    assert _section_titles(marks) == [msg.SECTION_RESULT, msg.SECTION_LIMITS, msg.SECTION_TAKE]
    heads = [m for m in marks if "border-radius:5px" in m]
    assert ">03<" in heads[-1] and ">04<" not in "".join(heads)
    glance = next(m for m in marks if msg.GLANCE_TITLE in m)
    assert msg.SECTION_EVIDENCE not in glance  # 없는 구획을 가리키지 않음


def _in_order(at) -> list:
    """본문에 그려진 것들을 화면에 나오는 순서대로 (칸·카드 안까지)."""

    def walk(node):
        for _, child in sorted(getattr(node, "children", {}).items()):
            yield child
            yield from walk(child)

    return list(walk(at.main))


def test_가상_데이터_안내는_한눈에_보기_위에_있고_주의_줄_맨_앞에도_나온다():
    """안내 상자가 한눈에 보기 아래에 있고 주의 줄은 «따로 걸린 것은 없어요»라, 맨 위 표만 보면 실제 값으로
    읽혔음 (2026-11-16)."""
    at, marks = _result_screen("status")
    shown = _in_order(at)
    box = next(i for i in at.info if i.value == msg.SYNTHETIC_ON)
    table = next(m for m in at.markdown if msg.GLANCE_TITLE in m.value)
    note_at = next(i for i, x in enumerate(shown) if x is box)
    assert note_at < next(i for i, x in enumerate(shown) if x is table)
    assert [i.value for i in at.info if "가상" in i.value] == [msg.SYNTHETIC_ON]  # 한 번만
    glance = next(m for m in marks if msg.GLANCE_TITLE in m)
    caution = glance.split(f">{msg.GLANCE_CAUTION}</span>")[1]
    assert caution.split(">")[1].startswith(msg.GLANCE_SYNTHETIC)


def test_한계가_없으면_화면에_빈_한계_구획과_칩을_내지_않는다(monkeypatch):
    """한계 줄이 없는 결과(notes 없는 센터 현황 등)에 빈 «한계» 펼치기가 나오고, 주의 줄은 «데이터의 한계는
    아래에 있어요»라고 했음 (2026-11-16)."""
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import result

    monkeypatch.setattr(result, "limit_lines", lambda a, doc=False: [])
    at, marks = _result_screen("status")
    assert _section_titles(marks) == [msg.SECTION_RESULT, msg.SECTION_TAKE]
    heads = [m for m in marks if "border-radius:5px" in m]
    assert ">01<" in heads[0] and ">02<" in heads[1]
    assert not any(e.label == msg.CARD_LIMITS for e in at.expander)
    glance = next(m for m in marks if msg.GLANCE_TITLE in m)
    assert msg.GLANCE_NO_CAUTION in glance
    assert msg.GLANCE_LIMITS_BELOW.strip() not in glance and msg.SECTION_LIMITS not in glance


def test_결론_옆에_가짜_사건_몇_번과_견줬는지_적힌다():
    at, marks = _result_screen()
    effect = at.session_state.analysis.effect
    if effect.verdict != "undecidable":
        verdict = next(m for m in marks if 'class="or-verdict"' in m)
        assert msg.CHIP_PLACEBO.format(n=effect.n_placebo) in verdict


def test_본문과_팝업의_글은_낱말_가운데서_줄이_바뀌지_않는다():
    """회색 설명 글이 «실제 사건만큼 크/게»처럼 끊겼음 (2026-11-15 사용자 제보). 사이드바는 그대로."""
    from views import ui

    rule = next(line for line in ui.CSS.split("}") if "keep-all !important" in line)
    assert '[data-testid="stMain"]' in rule and '[data-testid="stDialog"]' in rule
    assert "stSidebar" not in rule and "overflow-wrap: break-word" in rule  # 긴 경로는 그대로 끊김


def test_받아_가기는_무엇을_받을_수_있는지_목록으로_보여_준다():
    """단추 하나라 무엇이 만들어지는지 누르기 전엔 몰랐음 (2026-11-15). 반출 문안은 센터 데이터일 때만."""
    at, marks = _result_screen()
    assert msg.TAKE_INTRO in [c.value for c in at.caption]
    block = next(m for m in marks if msg.sentences(msg.TAKE_REPORT[1])[0] in m)
    assert all(name in block for name, _ in (msg.TAKE_REPORT, msg.TAKE_FIGURES, msg.TAKE_CODE))
    assert at.session_state.analysis.grade == "O" and msg.TAKE_REASON[0] not in block
    assert f"«{msg.MAKE_REPORT}»" in msg.TAKE_INTRO


def test_단계_표시는_칸마다_하는_일을_적고_지난_단계는_체크로_바꾼다():
    _, marks = _result_screen()
    bar = next(m for m in marks if 'class="or-steps"' in m)
    assert all(hint in bar for hint in msg.STEP_HINTS) and len(msg.STEP_HINTS) == len(msg.STEPS)
    assert "✓" + msg.STEPS[0][1:] in bar and msg.STEPS[2] in bar  # 지난 단계는 ✓, 지금 단계는 번호 그대로


def test_첫_화면은_질문_칸이_맨_위이고_버전_문구는_사용법_창에_있다(tmp_path, monkeypatch):
    """전에 만든 보고서 안내가 질문 칸을 밀어냈고, 화면 아래에 버전·규칙 번호가 늘 보였음 (2026-11-15)."""
    from oreum import __version__

    _old_run(monkeypatch, tmp_path)
    at = _app().run(timeout=30)
    assert not at.exception
    marks = [m.value for m in at.main.markdown]
    ask = next(i for i, v in enumerate(marks) if msg.CARD_ASK in v)
    old = [i for i, v in enumerate(marks) if 'class="or-notice' in v]
    assert old and ask < old[0]  # 질문 제목이 «전에 만든 보고서» 알림보다 위
    about = msg.ABOUT_VERSION.format(app=__version__, rules=1, hash="").split("(")[0]
    # 본문에는 맨 아래 한 줄로만 (2026-11-16에 되살림: 원본 데이터 문장과 함께 작은 글씨로)
    assert [i for i, c in enumerate(at.main.caption) if about in c.value] == [len(at.main.caption) - 1]
    at.button(key="help").click().run(timeout=30)
    assert sum(about in c.value for c in at.caption) == 2  # 사용법 창 안에도 있음


def test_추천_질문은_폼_사례와_이름이_같고_내장_데이터로_바로_분석된다():
    """추천을 늘리면서(2026-11-15) 눌러도 안 되는 예시가 섞이지 않게: 허브 데이터 사례는 계획 점검을
    통과하고, AI 화면의 허브 사례는 받을 파일·허브 호출 없이 바로 분석돼야 함.
    AI가 꺼져도 같은 이름이 폼을 채움.
    """
    import sys

    if str(MAIN.parent) not in sys.path:  # 이 시험만 따로 돌려도 views를 찾게
        sys.path.insert(0, str(MAIN.parent))
    from views.ask import PRESETS

    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from oreum.rules import default_rules

    assert set(PRESETS) == set(msg.FORM_EXAMPLES)
    shared = set(PRESETS) & set(msg.ASK_EXAMPLES)
    assert all(msg.ASK_EXAMPLES[k] == msg.FORM_EXAMPLES[k] for k in shared)
    rules, ready = default_rules(), 0
    for name, (ds, metric, kind, regions, start, end) in PRESETS.items():
        if not ds.startswith("hub:"):
            continue
        span = {"start": str(start), "end": str(end)}
        form = {"kind": kind, "metric_id": metric, "dataset_ids": [ds], "period": "D",
                "targets": [{"emd_nm": r, **span} for r in regions],
                "period_range": span if kind == "status" else None,
                "direction": "two", "commercial": False, "rain_use": True}  # fmt: skip
        check = plan_check(draft_from_form(form, name), rules)
        assert check.ok and not check.files.manual, name
        if name in shared:  # AI 화면에 내놓는 것은 인터넷 없이도 바로
            assert not check.hub_calls_needed, name
            ready += 1
    assert ready >= 3


def test_사용법_창은_한_줄에_한_단계씩_낱말이_끊기지_않게_그린다():
    """세 칸으로 나눠 «계획은 확/인하고»처럼 낱말 가운데서 줄이 바뀌었음 (2026-11-15 사용자 제보)."""
    at = _app().run(timeout=30)
    at.button(key="help").click().run(timeout=30)
    block = next(m.value for m in at.markdown if msg.INTRO_STEPS[0][1] in m.value)
    assert all(step in block and text in block for step, text in msg.INTRO_STEPS)
    assert "word-break:keep-all" in block


def test_믿어도_되나_목록은_줄마다_아이콘과_항목_이름이_있다():
    """«✓ 문장»과 «· 문장»이 한 덩어리 글이라 항목이 나뉘어 보이지 않았음 (2026-11-13)."""
    at = _app().run(timeout=30)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    effect = at.session_state.analysis.effect
    block = next(m.value for m in at.markdown if msg.CHECK_GROUP_TESTS in m.value)
    assert msg.CHECK_LINE_ROUTE[effect.route] in block
    assert f"<b>{msg.CHECK_TITLE['route']}</b>" in block and f"<b>{msg.CHECK_TITLE['rain']}</b>" in block
    assert block.count("display:flex") >= 2  # 줄마다 따로 (한 덩어리 글이 아님)
    # 검사한 것과 참고를 두 묶음으로, 묶음마다 아이콘의 뜻 (2026-11-13: «•»가 통과 못 한 검사처럼 읽혔음)
    tests, notes = block.index(msg.CHECK_GROUP_TESTS), block.index(msg.CHECK_GROUP_NOTES)
    assert tests < block.index(msg.CHECK_TITLE["pretrend"]) < notes < block.index(msg.CHECK_TITLE["route"])
    assert "•" not in block[tests:notes] and "✓" not in block[notes:] and "⚠" not in block[notes:]


def test_검사_목록에_참고가_없으면_참고_묶음_제목도_없다():
    from views import ui

    assert ui.CHECK_ICON["info"][0] == "•"
    html = []
    import streamlit as st

    orig = st.markdown
    st.markdown = lambda body, **_: html.append(body)
    try:
        ui.check_list([("ok", "가", "나"), ("warn", "다", "라")])
    finally:
        st.markdown = orig
    assert msg.CHECK_GROUP_TESTS in html[0] and msg.CHECK_GROUP_NOTES not in html[0]


def test_추천_예시의_센터_데이터_사례는_자료가_있는_기간이고_가상_묶음에_그_달이_다_있다():
    """«애월 외식업 현황»이 2026년 상반기였는데 센터의 포스 데이터는 2025-10까지 (2026-11-17).
    예시의 글과 폼에 채우는 날짜가 같은 해이고, 계획 점검을 통과하며, 내장 가상 묶음으로 끝까지 됨."""
    import sys

    if str(MAIN.parent) not in sys.path:
        sys.path.insert(0, str(MAIN.parent))
    from views.ask import PRESETS

    from oreum.config import SYNTHETIC_DIR
    from oreum.data.ingest import profile_csv
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from oreum.rules import default_rules
    from oreum.spec import get_spec

    center = {k: v for k, v in PRESETS.items() if v[0].startswith("center:")}
    assert set(center) == {"애월 외식업 현황"}
    for name, (ds, metric, kind, regions, start, end) in center.items():
        text = msg.FORM_EXAMPLES[name]
        assert f"{start.year}년" in text and msg.ASK_EXAMPLES[name] == text
        assert f"{end:%Y-%m}" <= get_spec(ds).available_to  # 명세의 끝 달 안
        form = {"kind": kind, "metric_id": metric, "dataset_ids": [ds], "period": get_spec(ds).period,
                "targets": [{"emd_nm": r, "start": str(start), "end": str(end)} for r in regions],
                "period_range": None, "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
        draft = draft_from_form(form, text)
        check = plan_check(draft, default_rules())
        assert check.ok and not check.problems, [p.detail for p in check.problems]
        m = profile_csv(SYNTHETIC_DIR / "center" / ds.split(":")[1], draft, check)
        assert not m.missing and check.files.manual == 12  # 필요한 열두 달이 폴더에 다 있음


def test_시연_S02_센터_폴더를_넣고_묶음_A에_수준_그림을_더하면_막힌다(tmp_path, monkeypatch):
    from datetime import date

    from oreum.config import SYNTHETIC_DIR

    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path)
    at = _app().run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(SYNTHETIC_DIR / "center" / "1-19")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert any("12개월 중 12개월 확인" in s.value for s in at.success)
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    assert not at.exception
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    assert any(msg.GATE_PASSED in s.value for s in at.success)
    captions = " ".join(c.value for c in at.caption)  # NFR-18: 설명을 누가 썼는지, 판정엔 AI를 안 씀
    assert msg.JUDGE_NO_AI in captions and "설명 문장" in captions
    at.checkbox(key="add_level").check().run(timeout=30)  # 선택을 바꾸면 잠겼던 보고서 버튼이 다시 열림
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    assert any("G3_GROWTH_WITH_LEVEL" in e.value for e in at.error)


def test_모르는_센터_파일을_화면에서_칼럼_연결한다(tmp_path):
    from datetime import date

    import pandas as pd

    from oreum.config import SYNTHETIC_DIR

    for f in (SYNTHETIC_DIR / "center" / "1-19").glob("*.csv"):
        df = pd.read_csv(f, dtype=str, encoding="utf-8")
        if "202501" in f.name:  # 한 달만 헤더를 바꿔 알아보지 못하게
            df = df.rename(columns={"sale_amt": "매출"})
        df.to_csv(tmp_path / f.name, index=False, encoding="utf-8")
    at = _app().run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(tmp_path)).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert any("12개월 중 11개월 확인" in s.value for s in at.warning)
    name = next(f.name for f in tmp_path.glob("*202501*.csv"))
    at.selectbox(key=f"map_{name}_sale_amt").set_value("매출")
    at.button(key=f"map_go_{name}").click().run(timeout=30)
    assert not at.exception
    assert any("12개월 중 12개월 확인" in s.value for s in at.success)


def test_폴더_확인_뒤_경로를_고치거나_파일을_지워도_멈추지_않는다(tmp_path):
    """전에는 FileNotFoundError로 앱 전체가 멈췄음 (2026-11-07 사용자 제보, oreum-0.2)."""
    import pandas as pd

    from oreum.config import SYNTHETIC_DIR

    src = tmp_path / "csv"
    src.mkdir()
    for f in (SYNTHETIC_DIR / "center" / "1-19").glob("*.csv"):
        df = pd.read_csv(f, dtype=str, encoding="utf-8")
        if "202501" in f.name:
            df = df.rename(columns={"sale_amt": "매출"})
        df.to_csv(src / f.name, index=False, encoding="utf-8")
    at = _app().run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(src)).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    name = next(f.name for f in src.glob("*202501*.csv"))
    # ① 확인 뒤 경로 칸만 다른 폴더로 고침 → 확인한 폴더에서 계속 엶
    at.text_input(key="center_dir").set_value(str(tmp_path)).run(timeout=30)
    assert not at.exception
    assert any(t.key == f"map_ds_{name}" for t in at.selectbox)
    # ② 확인 뒤 그 파일을 지움 → 멈추지 않고 다시 확인하라는 안내
    (src / name).unlink()
    at.run(timeout=30)
    assert not at.exception
    assert any(msg.GET_UNKNOWN_GONE.format(name=name) in w.value for w in at.warning)


def test_재방문_코드로_계획을_불러온다():
    from datetime import date

    from oreum.report.revisit import RevisitPlan, encode, format_code

    plan = RevisitPlan(
        kind="single", dataset_id="hub:583", metric_id="pop_visit", targets=("50130250",),
        start=date(2024, 11, 28), length=4, rules_version=1, seed=20261120,
    )  # fmt: skip
    code = encode(plan)
    at = _app().run(timeout=30)
    at.sidebar.text_input[0].set_value(format_code(code))  # 양식이라 누를 때 함께 넘어감
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert not at.exception and at.subheader[0].value == msg.REVIEW_TITLE
    shown = " ".join(m.value for m in at.markdown)
    # HTML 줄 안이라 «~»가 글자 그대로 (마크다운 취소선이 걸리지 않음, 2026-11-15 라벨 붙은 줄로 바꿈)
    assert "대정읍" in shown and ">2024-11-28 ~ 2024-12-01<" in shown


def test_재방문_코드_오타는_불러오기를_누르면_바로_알린다():
    """빈 칸이어도 버튼은 잠그지 않고 안내 (2026-11-05). 안내는 오른쪽 위 알림으로도 띄우고,
    다른 곳을 눌러 화면이 다시 그려져도 다음에 불러오기를 누를 때까지 남김 (2026-11-10 «반응이 없다»)."""
    at = _app().run(timeout=30)
    go = next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO)
    go.click().run(timeout=30)
    assert any(msg.REVISIT_EMPTY in e.value for e in at.sidebar.error)
    assert any(msg.REVISIT_EMPTY in t.value for t in at.toast)
    at.sidebar.toggle[0].set_value(True).run(timeout=30)  # 다른 곳을 눌러 다시 그림
    assert any(msg.REVISIT_EMPTY in e.value for e in at.sidebar.error)
    at.sidebar.text_input[0].set_value("2800-1NZZ-ZSRH-G800-0000-0816-MMG0-00EK")
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert any("맞지 않습니다" in e.value for e in at.sidebar.error)
    assert not any(msg.REVISIT_EMPTY in e.value for e in at.sidebar.error)  # 앞 안내는 바뀜


def test_모델_목록은_가격_없이_이름과_키_여부만():
    """1회 가격까지 보일 필요는 없음 (2026-11-10)."""
    at = _app().run(timeout=30)
    box = next(s for s in at.sidebar.selectbox if s.label == msg.SETTING_MODEL)
    labels = box.options  # AppTest는 format_func을 거친 글자를 줌
    assert labels and all("$" not in x and "1회" not in x for x in labels)
    assert all(x.endswith((msg.SETTING_MODEL_HAS_KEY, msg.SETTING_MODEL_NO_KEY)) for x in labels)


def test_계획_확인에서_업종_거르기를_넣는다():
    from datetime import date

    at = _app().run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    at.selectbox(key="filter_col").set_value("biz_mid_nm")
    at.text_input(key="filter_word").set_value("한식").run(timeout=30)
    next(b for b in at.button if b.label == msg.FILTER_ADD).click().run(timeout=30)
    assert not at.exception
    assert any("«한식» 글자가 든 행만" in m.value for m in at.markdown)
    assert at.session_state.draft.filters[0].contains == "한식" and at.session_state.check.ok
    # 넣은 뒤에도 펼쳐져 있고 칸은 비어 있음: 닫혀서 둘째 조건·빼기를 하려면 다시 펼쳐야 했음 (2026-11-16)
    box = next(e for e in at.expander if e.label == msg.FILTER_TITLE)
    assert box.proto.expanded and at.text_input(key="filter_word").value == ""


@pytest.mark.parametrize(
    ("column", "word", "caption", "warn"),
    [
        ("biz_mid_nm", "한식", "업종 표에서 이 말이 든 업종: 한식", None),
        (
            "biz_small_nm",
            "전문",
            "꼬치구이전문점, 곱창/양구이전문, 사철탕전문, 족발/보쌈전문, 불고기전문 등 ",
            None,
        ),
        (
            "biz_small_nm",
            "카페",
            "업종 표에서 이 말이 든 업종: 빠/카페, 보드게임카페",
            "«커피전문점»에 해당합니다",
        ),
        ("biz_mid_nm", "카페", None, "«커피전문점»에 해당합니다"),
    ],
)
def test_조건에_잡히는_업종_이름을_보이고_표에_없는_말은_막지_않고_알린다(column, word, caption, warn):
    """사용자가 직접 넣은 말은 막지 않음 (업종 표가 센터 파일과 같은지 확인되지 않음). 2026-11-16."""
    from datetime import date

    at = _app().run(timeout=30)
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    at.selectbox(key="filter_col").set_value(column)
    at.text_input(key="filter_word").set_value(word).run(timeout=30)
    next(b for b in at.button if b.label == msg.FILTER_ADD).click().run(timeout=30)
    assert not at.exception and at.session_state.check.ok  # 막지 않음
    captions = " ".join(c.value.replace("\\", "") for c in at.caption)
    assert (caption in captions) if caption else ("업종 표에서 이 말이 든 업종" not in captions)
    warns = " ".join(w.value for w in at.warning)
    assert (warn in warns) if warn else ("업종 표" not in warns)
    go = next(b for b in at.button if b.label in (msg.REVIEW_GO, msg.REVIEW_GO_RUN))
    assert not go.disabled


def test_좁히기_기본_칸의_예시를_그대로_넣어도_그_업종이_다_남는다():
    """기본 칸이 소분류인데 예시가 중분류 이름 «한식»이라 한식 18개 중 16개가 빠졌음 (2026-11-16)."""
    from datetime import date

    from oreum.data.synthetic_center import pos_biz

    at = _start()
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    box, word = at.selectbox(key="filter_col"), at.text_input(key="filter_word")
    assert box.value == "biz_mid_nm"
    assert any("예: 한식" in o for o in box.options)  # 칸 이름만으로는 무엇이 든 칸인지 알 수 없었음
    biz = pos_biz()
    for col, words in msg.FILTER_EXAMPLES.items():  # 예시는 명세 코드표에 실제로 있는 이름
        assert set(words) <= set(biz[col]), col
    shown = word.placeholder.removeprefix("예) ")
    assert shown in set(biz[box.value])  # 칸의 이름 그대로라, 넣으면 그 업종의 소분류가 다 남음


# ---------------------------------------------------------------- 전체 점검(2026-11-05)에서 고친 것


def _form(at, *, kind="single", regions=("대정읍",), start=None, end=None, metric=None):
    from datetime import date

    if metric:
        box = at.selectbox(key="f_metric")
        box.set_value(next(o for o in box.options if metric in o))
    at.radio(key="f_kind").set_value(kind).run(timeout=30)
    if kind == "single":
        at.selectbox(key="f_one").set_value(regions[0])
    elif kind != "islandwide":
        at.multiselect(key="f_regions").set_value(list(regions))
    at.date_input[0].set_value(start or date(2024, 11, 28))
    at.date_input[1].set_value(end or date(2024, 12, 1))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    return at


@pytest.mark.parametrize(
    ("kw", "want"),
    [
        ({"kind": "status", "regions": ()}, "지역을 한 곳 이상"),
        ({"kind": "multi", "regions": ("대정읍",)}, "2곳 이상"),
        ({"start": date(2024, 12, 1), "end": date(2024, 11, 28)},
         "종료일(2024-11-28)이 시작일(2024-12-01)보다 빠릅니다"),
    ],
)  # fmt: skip
def test_폼_입력_오류는_한국어_한_줄로(kw, want):
    at = _form(_app().run(timeout=30), **kw)
    errors = " ".join(e.value for e in at.error)
    assert want in errors and "validation" not in errors and "pydantic" not in errors
    assert "multi" not in errors and "single" not in errors  # 내부 이름이 화면에 나오지 않게


def test_내장_데이터로_못_하는_계획은_계획_확인에서_막는다(monkeypatch, bundle_from_2023_11):
    """예전엔 계획 확인을 통과하고 분석 실행에서야 «덮지 않습니다»로 막혔음."""
    from datetime import date

    monkeypatch.setattr("oreum.pipeline.fetch_hub", lambda *a, **k: type("C", (), {"days_missing": [1]})())
    at = _form(_app().run(timeout=30), start=date(2024, 3, 1), end=date(2024, 3, 31))
    assert any("이후인 경우만 판정할 수 있습니다" in e.value for e in at.error)
    assert next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).disabled
    assert not any("하루 한도" in w.value for w in at.warning)  # 보충을 껐으면 한도 안내는 없음


def test_보충을_켜도_하루_한도를_넘으면_계획_확인에서_막는다(monkeypatch, bundle_from_2023_11):
    """«이대로는 분석할 수 없습니다»라고 알리면서 «이 계획으로 분석»은 눌려, 받기 화면에 가서야 막혔음
    (2026-11-13 사용자 제보: 제주 전체, 예년 자료를 받으려면 5,971회)."""
    from datetime import date, timedelta

    days = [date(2021, 7, 1) + timedelta(days=i) for i in range(853)]
    monkeypatch.setattr("oreum.pipeline.fetch_hub", lambda *a, **k: type("C", (), {"days_missing": days})())
    at = _app().run(timeout=30)
    at.sidebar.toggle[1].set_value(True).run(timeout=30)  # 인터넷으로 허브 데이터 보충
    at = _form(at, kind="islandwide", start=date(2024, 7, 1), end=date(2024, 8, 31))
    assert not at.exception
    assert any("예년 같은 기간" in w.value and "사건 기간" not in w.value for w in at.warning)
    errors = " ".join(e.value for e in at.error)
    assert "허브에서 받기에는 하루 한도를 넘어요" in errors and "예년 같은 기간 자료가 필요한데" in errors
    assert "켜면 허브에서 받아" not in errors  # 이미 켰으므로 «켜면 됩니다»는 틀림
    # 계획 카드: 통째 기간이 아니라 해마다 같은 기간만 받는다고 적음 (2026-11-13)
    notes = " ".join(c.value for c in at.caption)
    for year in (2021, 2022, 2023, 2024):
        assert msg.md(f"{year}-07-01 ~ {year}-08-31") in notes
    assert msg.md("2021-07-01 ~ 2024-08-31") not in notes
    assert next(b for b in at.button if b.label in (msg.REVIEW_GO_RUN, msg.REVIEW_GO)).disabled


def test_받기_화면이_센터_CSV가_없을_때_가상_데이터로_미리_보는_길을_알린다():
    from datetime import date

    at = _form(
        _app().run(timeout=30), kind="status", regions=("애월읍",),
        start=date(2025, 1, 1), end=date(2025, 6, 30), metric="외식업 포스 이용 현황(읍면동): 총매출액",
    )  # fmt: skip
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    assert msg.GET_CENTER_NO_FILES in [c.value for c in at.caption]
    assert msg.SETTING_SYNTHETIC in msg.GET_CENTER_NO_FILES  # 안내가 부르는 이름이 실제 설정 이름과 같음
    at.toggle(key="synthetic").set_value(True).run(timeout=30)  # 켜면 CSV 칸과 함께 안내도 사라짐
    assert msg.GET_CENTER_NO_FILES not in [c.value for c in at.caption]


def test_빈_폴더는_한_줄로_알리고_센터_결과에_유동인구_한계가_없다(tmp_path, monkeypatch):
    from datetime import date

    from oreum.config import SYNTHETIC_DIR

    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path / "runs")
    at = _form(
        _app().run(timeout=30), kind="status", regions=("애월읍",),
        start=date(2025, 1, 1), end=date(2025, 6, 30), metric="외식업 포스 이용 현황(읍면동): 총매출액",
    )  # fmt: skip
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    (tmp_path / "empty").mkdir()
    at.text_input(key="center_dir").set_value(str(tmp_path / "empty")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert [e.value for e in at.error] == [msg.GET_FOLDER_NO_CSV]
    assert not any(b.label == msg.GET_RUN_PARTIAL for b in at.button)
    at.text_input(key="center_dir").set_value(str(SYNTHETIC_DIR / "center" / "1-19")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    captions = " ".join(c.value for c in at.caption)
    assert msg.LIMIT_POP_ESTIMATE not in captions and msg.LIMIT_SPILLOVER not in captions
    assert any(m.label.startswith("41곳 중 순위") for m in at.metric)  # 법정동 데이터는 41곳
    # 순위가 무엇을 언제부터 언제까지 견준 것인지, 왜 43곳이 아닌지 (2026-11-13)
    a = at.session_state.analysis
    captions = " ".join(c.value for c in at.caption)
    assert msg.STATUS_RANK_LESS.format(total=43, n=2) in captions
    assert str(a.plan.fetch_range.start) in captions and "총매출액" in captions
    assert msg.STATUS_RANK_NOT_EFFECT not in captions  # 현황에는 «효과와 다른 숫자» 말이 필요 없음


STAFF_PW = "damdang-2026"


def _set_staff_password(at, pw: str = STAFF_PW):
    """설정 «AI·허브 키»에서 담당자 암호를 처음 정합니다."""
    at.sidebar.text_input(key="lock_new").set_value(pw)
    at.sidebar.text_input(key="lock_again").set_value(pw)
    return at.sidebar.button(key="lock_set").click().run(timeout=30)


def _save_key(at, box: str, value: str, pw: str | None = STAFF_PW):
    at.sidebar.text_input(key=f"key_{box}").set_value(value)
    if pw is not None:
        at.sidebar.text_input(key="lock_pw").set_value(pw)
    return at.sidebar.button(key=f"save_{box}").click().run(timeout=30)


def _restart_server() -> None:
    """오름을 껐다 켠 것처럼: 풀린 키는 프로세스 메모리에만 있음."""
    from oreum import keylock

    keylock._open.clear()
    keylock._fails.clear()


def _disk() -> str:
    """오름 폴더에 저장된 글자 전부 (.env와 키 잠금 파일)."""
    import oreum.config as config

    files = (config.ENV_PATH, config.lock_path())
    return "".join(f.read_text(encoding="utf-8") for f in files if f.exists())


def test_담당자_암호를_정하기_전에는_키_칸이_없다():
    """키를 글자 그대로 저장하는 길이 화면에 없어야 함 (2026-11-16: .env를 열면 키가 보였음)."""
    import oreum.config as config

    at = _app().run(timeout=30)
    assert any(msg.LOCK_SET_NOTE in c.value for c in at.sidebar.caption)
    assert not [t for t in at.sidebar.text_input if (t.key or "").startswith("key_")]
    at.sidebar.text_input(key="lock_new").set_value("damdang-2026")
    at.sidebar.text_input(key="lock_again").set_value("damdang-2027")
    at.sidebar.button(key="lock_set").click().run(timeout=30)
    assert any(msg.LOCK_MISMATCH in w.value for w in at.sidebar.warning)
    _set_staff_password(at, "short")
    assert any(msg.LOCK_WEAK in w.value for w in at.sidebar.warning)
    assert config.lock_state() == "none"
    _set_staff_password(at)
    assert not at.exception and config.lock_state() == "open"
    assert any(msg.LOCK_SET_DONE in x.value for x in at.sidebar.success)
    assert at.sidebar.text_input(key="key_anthropic").value == ""
    assert STAFF_PW not in _disk()


def test_설정에_허브_키_칸이_있다():
    """센터가 자기 허브 키를 넣는 곳 (데이콘 답변: 참가자 키를 쓰지 말고 설정 방법 제공)."""
    at = _set_staff_password(_app().run(timeout=30))
    assert any(msg.SETTING_HUB_KEY in c.value for c in at.sidebar.caption)
    assert any(t.key == "key_hub" for t in at.sidebar.text_input)


def test_키를_저장하면_저장된_키가_바로_바뀐다(monkeypatch):
    """전에는 «저장된 키: (없음)»이 새로고침해야 바뀌었음 (2026-11-07 사용자 제보)."""
    monkeypatch.delenv("JEJU_HUB_KEY", raising=False)
    at = _set_staff_password(_app().run(timeout=30))
    hub = lambda: next(c.value for c in at.sidebar.caption if msg.SETTING_HUB_KEY in c.value)  # noqa: E731
    assert "(없음)" in hub()
    at.sidebar.button(key="save_hub").click().run(timeout=30)  # 빈 칸이면 안내만
    assert any(msg.SETTING_KEY_EMPTY in w.value for w in at.sidebar.warning)
    _save_key(at, "hub", "abcd-test-value")
    assert not at.exception
    assert "abcd…" in hub()  # 같은 화면에서 바로
    assert any(msg.SETTING_AI_KEY_DONE in s.value for s in at.sidebar.success)
    assert at.sidebar.text_input(key="key_hub").value == ""  # 붙여 넣은 키는 칸에서 지움
    assert at.sidebar.text_input(key="lock_pw").value == ""  # 암호도 칸에 남기지 않음
    assert "abcd-test-value" not in _disk()  # 디스크에는 암호화된 것만
    at.run(timeout=30)  # 다른 걸 누르면 저장 안내는 사라지고 키 표시는 남음
    assert not at.sidebar.success and "abcd…" in hub()


def test_다른_칸의_키는_저장하지_않는다(monkeypatch):
    """허브 키를 OpenAI 칸에 넣어도 저장되고 «AI 연결됨»이 나왔음 (2026-11-13 사용자 제보)."""
    import oreum.config as config

    for name in config.SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    at = _set_staff_password(_app().run(timeout=30))
    ai, other_ai = "sk-test-synthetic-value", "sk-ant-" + "test"
    wrong = {"openai": ["abcd-hub-test", other_ai], "anthropic": ["abcd-hub-test", ai], "hub": [ai, other_ai]}
    for box, values in wrong.items():
        for value in values:
            _save_key(at, box, value)
            assert not at.exception
            assert any(msg.SETTING_KEY_WRONG in w.value for w in at.sidebar.warning), (box, value)
            assert not at.sidebar.success
            assert at.sidebar.text_input(key=f"key_{box}").value == ""  # 틀린 키도 칸에 남기지 않음
    assert config.saved_keys() == []  # 아무것도 저장되지 않음
    right = {"openai": ai, "anthropic": other_ai, "hub": "abcd-hub-test"}
    for box, value in right.items():  # 맞는 칸에는 그대로 저장됨
        _save_key(at, box, value)
        assert any(msg.SETTING_AI_KEY_DONE in s.value for s in at.sidebar.success), box
        assert not at.sidebar.warning
    assert len(config.saved_keys()) == 3
    assert not any(v in _disk() for v in right.values())


def test_풀려_있어도_담당자_암호_없이는_키를_바꾸거나_지울_수_없다():
    """서버가 켜진 동안 키는 풀려 있음: 그때 이용자가 담당자의 키를 바꾸거나 지우지 못해야 함."""
    import oreum.config as config

    at = _set_staff_password(_app().run(timeout=30))
    _save_key(at, "anthropic", "sk-ant-" + "staff-key")
    _save_key(at, "anthropic", "sk-ant-" + "someone-else", pw=None)
    assert any(msg.LOCK_NEED_PW in w.value for w in at.sidebar.warning)
    _save_key(at, "anthropic", "sk-ant-" + "someone-else", pw="guess-guess")
    assert any(msg.LOCK_WRONG in w.value for w in at.sidebar.warning)
    assert config.read_env("ANTHROPIC_API_KEY") == "sk-ant-" + "staff-key"
    at.sidebar.checkbox(key="keys_remove_ok").check().run(timeout=30)
    at.sidebar.button(key="keys_remove_go").click().run(timeout=30)  # 암호 없이 지우기
    assert any(msg.LOCK_NEED_PW in w.value for w in at.sidebar.warning)
    assert config.saved_keys() == ["ANTHROPIC_API_KEY"]
    at.sidebar.button(key="lock_relock").click().run(timeout=30)  # 암호 없이 다시 잠그기
    assert config.lock_state() == "open"
    at.sidebar.text_input(key="lock_pw").set_value(STAFF_PW)
    at.sidebar.checkbox(key="keys_remove_ok").check().run(timeout=30)
    at.sidebar.button(key="keys_remove_go").click().run(timeout=30)
    assert not at.exception and config.saved_keys() == [] and config.lock_state() == "none"
    assert any(msg.KEYS_REMOVE_DONE.format(n=1) in s.value for s in at.sidebar.success)


def test_오름을_다시_켜면_키가_잠겨_있고_담당자_암호로_푼다():
    import oreum.config as config

    at = _set_staff_password(_app().run(timeout=30))
    _save_key(at, "anthropic", "sk-ant-" + "staff-key")
    _restart_server()
    at = _app().run(timeout=30)
    assert not at.exception and config.lock_state() == "locked"
    assert any(msg.LOCK_LOCKED in c.value for c in at.sidebar.caption)
    shown = next(c.value for c in at.sidebar.caption if msg.SETTING_AI_KEYS["anthropic"] in c.value)
    assert msg.SETTING_AI_KEY_LOCKED in shown and "sk-a" not in shown
    assert any(msg.AI_LOCKED in c.value for c in at.sidebar.caption)  # «키가 없어»가 아니라 «잠겨 있어»
    at.sidebar.button(key="lock_unlock").click().run(timeout=30)
    assert any(msg.LOCK_NEED_PW in w.value for w in at.sidebar.warning)
    at.sidebar.text_input(key="lock_pw").set_value("guess-guess")
    at.sidebar.button(key="lock_unlock").click().run(timeout=30)
    assert any(msg.LOCK_WRONG in w.value for w in at.sidebar.warning) and config.lock_state() == "locked"
    at.sidebar.text_input(key="lock_pw").set_value(STAFF_PW)
    at.sidebar.button(key="lock_unlock").click().run(timeout=30)
    assert not at.exception and config.lock_state() == "open"
    assert any(msg.LOCK_UNLOCKED in s.value for s in at.sidebar.success)
    assert config.read_env("ANTHROPIC_API_KEY") == "sk-ant-" + "staff-key"
    at.sidebar.text_input(key="lock_pw").set_value(STAFF_PW)
    at.sidebar.button(key="lock_relock").click().run(timeout=30)
    assert config.lock_state() == "locked" and config.read_env("ANTHROPIC_API_KEY") is None


def test_암호를_거듭_틀리면_잠깐_받지_않는다():
    import oreum.config as config
    from oreum import keylock

    at = _set_staff_password(_app().run(timeout=30))
    _restart_server()
    at = _app().run(timeout=30)
    for _ in range(keylock.MAX_TRIES):
        at.sidebar.text_input(key="lock_pw").set_value("guess-guess")
        at.sidebar.button(key="lock_unlock").click().run(timeout=30)
        assert any(msg.LOCK_WRONG in w.value for w in at.sidebar.warning)
    at.sidebar.text_input(key="lock_pw").set_value(STAFF_PW)  # 맞는 암호도 기다려야 함
    at.sidebar.button(key="lock_unlock").click().run(timeout=30)
    assert any("초 뒤에" in w.value for w in at.sidebar.warning) and config.lock_state() == "locked"


def test_암호_없이_저장돼_있던_키는_암호를_정하면_암호화해_옮긴다():
    """잠금이 생기기 전의 패키지에서 넣은 키, 개발 PC의 .env."""
    import oreum.config as config

    config.ENV_PATH.write_text("JEJU_HUB_KEY=abcd-hub-old\nJEJU_HUB_QUOTA_POP=20000\n", encoding="utf-8")
    at = _app().run(timeout=30)
    assert any(msg.LOCK_SET_PLAIN.format(n=1) in c.value for c in at.sidebar.caption)
    _set_staff_password(at)
    assert not at.exception and config.read_env("JEJU_HUB_KEY") == "abcd-hub-old"
    assert "abcd-hub-old" not in _disk() and "JEJU_HUB_QUOTA_POP=20000" in _disk()


def test_담당자_암호를_바꾼다():
    import oreum.config as config

    at = _set_staff_password(_app().run(timeout=30))
    _save_key(at, "hub", "abcd-hub-test")
    at.sidebar.checkbox(key="lock_change").check().run(timeout=30)
    at.sidebar.text_input(key="lock_new").set_value("new-pass-2026")
    at.sidebar.text_input(key="lock_again").set_value("new-pass-2026")
    at.sidebar.button(key="lock_change_go").click().run(timeout=30)  # 지금 암호 없이는 안 됨
    assert any(msg.LOCK_NEED_PW in w.value for w in at.sidebar.warning)
    at.sidebar.text_input(key="lock_pw").set_value(STAFF_PW)
    at.sidebar.text_input(key="lock_new").set_value("new-pass-2026")
    at.sidebar.text_input(key="lock_again").set_value("new-pass-2026")
    at.sidebar.button(key="lock_change_go").click().run(timeout=30)
    assert not at.exception and any(msg.LOCK_CHANGE_DONE in s.value for s in at.sidebar.success)
    _restart_server()
    with pytest.raises(Exception, match="암호"):
        config.unlock_keys(STAFF_PW)
    config.unlock_keys("new-pass-2026")
    assert config.read_env("JEJU_HUB_KEY") == "abcd-hub-test"


def test_되묻기에_직접_답하면_다음_되묻기에서_칸이_비어_있다(monkeypatch):
    """전에는 «애월로 보여줘»를 보낸 뒤 다음 되묻기 칸에 그 글이 그대로 남았음 (2026-11-07 사용자 제보)."""
    from types import SimpleNamespace as NS

    def ask(q, i):
        tool = NS(
            type="tool_use", id=f"tu_ask_{i}", name="ask_user", input={"question": q, "options": ["예"]}
        )
        return NS(content=[tool], stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))

    class Fake:  # AI 대신 되묻기만 두 번 하는 가짜 (API 호출·비용 없음)
        def __init__(self):
            self.messages, self.replies = self, [ask("어느 곳인가요?", 0), ask("언제인가요?", 1)]

        def create(self, **_):
            return self.replies.pop(0)

    fake = Fake()
    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: fake)
    at = _app().run(timeout=30)
    at.text_area(key="question").set_value("축제 효과 보여줘")
    next(b for b in at.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    assert any("어느 곳인가요?" in i.value for i in at.info)
    at.text_input(key="ask_other").set_value("애월로 보여줘")
    next(b for b in at.button if b.label == "보내기").click().run(timeout=30)
    assert not at.exception
    assert any("언제인가요?" in i.value for i in at.info)
    assert at.text_input(key="ask_other").value == ""


# ---------------------------------------------------------------- 화면 점검(2026-11-05 저녁)에서 고친 것


def _start():
    return _app().run(timeout=30)


def test_폼_목록에는_지역을_견줄_수_있는_데이터만_나온다():
    """버스 이용자(허브 613)를 고르면 분석 실행에서 영어 오류 화면이 났음 (A1)."""
    options = _start().selectbox(key="f_metric").options
    assert not any("버스" in o or "격자" in o or "_v0" in o for o in options)
    assert options[0].startswith(msg.FORM_TAG_READY)
    assert any(o.startswith(msg.FORM_TAG_CENTER) for o in options)


def test_차례로_시작한_사업은_지역별_시작일만_받는다():
    """공통 시작일이 지역마다 그대로 채워져 늘 막히던 것 (A3)."""
    at = _start()
    at.radio(key="f_kind").set_value("staggered").run(timeout=30)
    at.multiselect(key="f_regions").set_value(["구좌읍", "성산읍"]).run(timeout=30)
    assert at.date_input(key="st_구좌읍").value is None
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert any("구좌읍 시작일을 적어 주세요" in e.value for e in at.error)
    at.date_input(key="st_구좌읍").set_value(date(2024, 8, 1))
    at.date_input(key="st_성산읍").set_value(date(2024, 8, 8))
    at.date_input(key="f_end").set_value(date(2024, 8, 31))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "review"
    assert [t.start for t in at.session_state.draft.targets] == [date(2024, 8, 1), date(2024, 8, 8)]


def test_내장_데이터만_쓰면_날짜_범위와_제주_전체_안내가_폼에_나온다():
    """계획 확인에서야 막히던 것을 폼에서 미리 (A4·A5)."""
    at = _start()
    assert at.date_input(key="f_start").min is not None
    assert any("효과 판정은 사건 시작이" in c.value for c in at.caption)
    island = at.radio(key="f_kind")
    # 내장 데이터가 예년(직전 3년)까지 덮을 만큼 길면 «예년 자료가 있는 기간만», 짧으면 «인터넷 보충 필요».
    # 내국인 유동인구를 2019년부터 넣은 뒤에도 «내장 데이터에 예년 자료 없음»이라고 했음 (2026-11-18)
    from oreum.data import bundle

    start, end = bundle.coverage()
    want = msg.FORM_NEED_PAST if (end - start).days >= 365 * 4 else msg.FORM_NEED_NET
    assert want in island.format_func("islandwide")


def test_계획_고치기는_지금_계획을_폼에_채워_돌아간다():
    """«다시 묻기»를 누르면 폼이 기본값으로 돌아가던 것 (A6)."""
    at = _form(_start(), regions=("애월읍",), start=date(2024, 9, 14), end=date(2024, 9, 18))
    assert at.session_state.step == "review"
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=30)
    assert at.session_state.step == "ask"
    assert at.selectbox(key="f_one").value == "애월읍"
    assert at.date_input(key="f_start").value == date(2024, 9, 14)


def test_AI가_없으면_추천을_누를_때_폼이_채워진다():
    """질문 칸만 바뀌고 폼은 그대로라 헷갈리던 것 (C16)."""
    at = _start()
    at.button(key="ex_애월 추석 연휴").click().run(timeout=30)
    assert at.selectbox(key="f_one").value == "애월읍"
    assert at.date_input(key="f_start").value == date(2024, 9, 14)
    assert "추석" in at.text_area(key="question").value


def test_추천을_고른_뒤_폼을_바꾸면_제목은_질문_대신_실제_계획이다():
    """«애월 추석 연휴»를 고르고 지역을 구좌읍으로 바꾸면, 제목은 «… 애월읍 방문객이 늘었나»인 채
    구좌읍을 분석했음 (2026-11-17 사용자 제보). 폼을 바꾸지 않으면 질문이 그대로 제목."""
    at = _start()
    at.button(key="ex_애월 추석 연휴").click().run(timeout=30)
    at.selectbox(key="f_one").set_value("구좌읍").run(timeout=30)
    assert "애월읍" in at.text_area(key="question").value  # 질문 칸은 사용자의 것이라 건드리지 않음
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    d = at.session_state.draft
    assert d.question == "(폼 입력)" and [t.emd_nm for t in d.targets] == ["구좌읍"]
    shown = " ".join(m.value for m in at.markdown)
    assert "«구좌읍 2024" in shown and "애월읍 방문객이 늘었나" not in shown

    same = _start()
    same.button(key="ex_애월 추석 연휴").click().run(timeout=30)
    next(b for b in same.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert same.session_state.draft.question == msg.FORM_EXAMPLES["애월 추석 연휴"]


def test_추천_뒤에_질문을_직접_고쳐_쓰면_그_질문이_제목이다():
    at = _start()
    at.button(key="ex_애월 추석 연휴").click().run(timeout=30)
    at.selectbox(key="f_one").set_value("구좌읍").run(timeout=30)
    at.text_area(key="question").set_value("구좌읍 추석 연휴 방문객").run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert at.session_state.draft.question == "구좌읍 추석 연휴 방문객"


def test_지역을_네_곳_넘게_고르면_고르는_자리에서_바로_알린다():
    """전에는 «계획 확인»을 눌러야 «4곳까지»를 알았음 (2026-11-17 사용자 제보)."""
    at = _start()
    at.radio(key="f_kind").set_value("multi").run(timeout=30)
    four = ["대정읍", "조천읍", "구좌읍", "한경면"]
    at.multiselect(key="f_regions").set_value(four).run(timeout=30)
    assert not [w for w in at.warning if "4곳까지" in w.value]
    at.multiselect(key="f_regions").set_value([*four, "우도면", "일도1동"]).run(timeout=30)
    assert msg.FORM_TOO_MANY.format(max=4, n=6, over=2) in [w.value for w in at.warning]
    assert "You can only" not in " ".join(w.value for w in at.warning)  # 영어 안내가 아님


def test_결과_화면은_보고서_전에도_재방문_코드와_뒤로_가기가_있다(tmp_path, monkeypatch):
    """재방문 코드는 보고서를 만들어야만 보였고, 결과에서 계획으로 돌아갈 길이 없었음 (C19·C20)."""
    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path)
    at = _start()
    at.sidebar.toggle[0].set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert at.session_state.step == "result" and len(at.code) == 1
    assert "render" not in at.session_state
    at.button(key="back_result").click().run(timeout=30)
    assert at.session_state.step == "review"


def test_기록_지우기는_확인을_눌러야_열린다():
    """한 번 누르면 바로 전부 지워지던 것 (C23)."""
    at = _start()
    go = next(b for b in at.sidebar.button if b.label == msg.CLEAR_RUNS_GO)
    assert go.disabled


def test_AI가_넣은_업종_좁히기는_알리고_빼면_전체를_본다(monkeypatch):
    """«카페 창업»에 AI가 «카페»만 보는 조건을 넣었는데 «거르기»라 «카페 빼기»로 읽혔음 (2026-11-07 제보)."""
    from types import SimpleNamespace as NS

    plan = {"kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
            "targets": [{"emd_nm": "애월읍", "start": "2026-01-01", "end": "2026-06-30"}],
            "period_range": None, "direction": "two", "commercial": False, "rain_use": False,
            "filters": [{"column": "biz_small_nm", "contains": "커피전문점"}]}  # fmt: skip

    class Fake:
        def __init__(self):
            self.messages = self

        def create(self, **_):
            tool = NS(type="tool_use", id="p1", name="submit_plan", input=plan)
            return NS(content=[tool], stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))

    fake = Fake()
    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: fake)
    at = _app().run(timeout=30)
    at.text_area(key="question").set_value("카페를 창업하고 싶어")
    next(b for b in at.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "review"
    assert any("«커피전문점»만 봐요" in m.value for m in at.markdown)
    assert any(msg.FILTER_MATCHES.format(names="커피전문점") in c.value for c in at.caption)
    assert any(msg.FILTER_BY_AI in c.value for c in at.caption)
    next(b for b in at.button if b.label == msg.FILTER_CLEAR).click().run(timeout=30)
    assert not at.session_state.draft.filters
    assert not any(msg.FILTER_BY_AI in c.value for c in at.caption)


# ---------------------------------------------------------------- «AI가 정한 것» 안내 (2026-11-08)


def _fake_submit(monkeypatch, plan: dict):
    """AI 대신 plan_check → submit_plan을 차례로 부르는 가짜 (API 호출·비용 없음)."""
    from types import SimpleNamespace as NS

    def use(name, i):
        tool = NS(type="tool_use", id=f"tu_{name}_{i}", name=name, input=plan)
        return NS(content=[tool], stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))

    class Fake:
        def __init__(self):
            self.messages, self.replies = self, [use("plan_check", 0), use("submit_plan", 1)]

        def create(self, **_):
            return self.replies.pop(0)

    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: Fake())


STATUS_PLAN = {
    "kind": "status", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
    "targets": [{"emd_nm": "애월읍", "start": "2024-01-01", "end": "2024-06-30"}], "period_range": None,
    "direction": "two", "commercial": False, "rain_use": False, "filters": [],
}  # fmt: skip


def _ask_ai(at, question):
    at.text_area(key="question").set_value(question)
    next(b for b in at.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    return at


def test_AI가_기간을_정한_현황_계획은_확인_화면에서_알린다(monkeypatch):
    _fake_submit(monkeypatch, STATUS_PLAN)
    at = _ask_ai(_start(), "애월 카페 손님 요즘 어때")
    assert not at.exception and at.session_state.step == "review"
    warn = " ".join(w.value for w in at.warning)
    assert msg.NOTE_TITLE in warn
    assert r"이렇게 잡았어요: 2024-01-01 \~ 2024-06-30." in warn  # «~»는 취소선 방지
    assert "«카페»만이 아니라 애월읍 전체의 방문인구를 봅니다" in warn


def test_기간_없는_현황이_자료_밖이면_되묻지_않고_최근_12개월로_당겨_알린다(monkeypatch):
    """프롬프트 기본값(지난달까지 12개월)이 내장 자료 밖이라 현황 질문마다 되물었음 (2026-11-16)."""
    import pandas as pd

    from oreum.data import bundle

    end = bundle.coverage()[1]  # 내장 자료의 끝 (달의 말일)
    late = pd.Period(end, "M") + 2  # AI가 잡은 기본 기간: 자료 끝보다 두 달 뒤까지 12개월
    span = {"start": str((late - 11).start_time.date()), "end": str(late.end_time.date())}
    _fake_submit(monkeypatch, {**STATUS_PLAN, "targets": [{"emd_nm": "애월읍", **span}]})
    at = _ask_ai(_start(), "애월읍 방문객 요즘 어때")
    assert not at.exception and at.session_state.step == "review"
    t = at.session_state.draft.targets[0]
    assert t.end == end and at.session_state.check.ok
    assert t.start == (pd.Period(end, "M") - 11).start_time.date()
    warn = " ".join(w.value.replace("\\", "") for w in at.warning)
    assert f"기간을 말씀하지 않아 자료가 있는 최근 12개월({t.start} ~ {t.end})로 봤어요." in warn


def test_계획_고치기를_눌러도_질문_칸에는_사용자가_쓴_글이_남는다(monkeypatch):
    """전에는 칸의 글이 가린 글(«… [수치] 들여서 …»)로 바뀌었음 (2026-11-16)."""
    _fake_submit(monkeypatch, STATUS_PLAN)
    q = "우리 가게가 300만원 들여서 한 행사 뒤 애월읍 방문객 2024년 상반기 추이"
    at = _ask_ai(_start(), q)
    assert at.session_state.step == "review" and "[수치]" in at.session_state.draft.question
    at = _fix_plan(at)
    assert at.text_area(key="question").value == q


def test_질문에_다_있으면_AI가_정한_것_안내가_없다(monkeypatch):
    _fake_submit(monkeypatch, STATUS_PLAN)
    at = _ask_ai(_start(), "애월읍 방문객 2024년 상반기 추이")
    assert at.session_state.step == "review"
    assert not any(msg.NOTE_TITLE in w.value for w in [*at.warning, *at.caption])


def test_재방문_코드로_불러온_계획에는_앞_AI_계획의_안내와_기록이_남지_않는다(monkeypatch):
    """전에는 재방문 코드로 불러와도 앞 AI 계획 기록(loop)이 남아 «AI가 계획을 n번 고쳤고»가 떴음."""
    from oreum.report.revisit import RevisitPlan, encode, format_code

    _fake_submit(monkeypatch, STATUS_PLAN)
    at = _ask_ai(_start(), "애월 카페 손님 요즘 어때")
    assert any(msg.NOTE_TITLE in w.value for w in at.warning)
    plan = RevisitPlan(
        kind="single", dataset_id="hub:583", metric_id="pop_visit", targets=("50130250",),
        start=date(2024, 11, 28), length=4, rules_version=1, seed=20261120,
    )  # fmt: skip
    at.sidebar.text_input[0].set_value(format_code(encode(plan)))
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert not at.exception and "loop" not in at.session_state
    assert not any(msg.NOTE_TITLE in w.value for w in [*at.warning, *at.caption])


CENTER_PLAN = {
    **STATUS_PLAN, "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
    "filters": [{"column": "biz_mid_nm", "contains": "한식"}],
}  # fmt: skip


def _fix_plan(at):
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=30)
    assert at.session_state.step == "ask"
    return at


def _resubmit(at):
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "review"
    return at


def _notes_shown(at) -> bool:
    return any(msg.NOTE_TITLE in w.value for w in at.warning)


def test_계획_고치기에서_그대로_다시_내면_안내와_좁히기가_남는다(monkeypatch):
    """전에는 폼을 거치면 좁히기(«한식»)가 말없이 사라지고 «AI가 정한 것» 안내도 사라졌음."""
    _fake_submit(monkeypatch, {**CENTER_PLAN, "filters": []})
    at = _ask_ai(_start(), "애월 카페 매출 요즘 어때")
    assert _notes_shown(at)
    at = _resubmit(_fix_plan(at))
    assert _notes_shown(at), "값을 바꾸지 않았으면 AI가 정한 기간 안내가 남아야 함"
    at = _resubmit(_fix_plan(at))  # 두 번 연속 고쳐도
    assert _notes_shown(at)


def test_계획_고치기를_거쳐도_좁히기를_잃지_않는다(monkeypatch):
    _fake_submit(monkeypatch, CENTER_PLAN)
    at = _ask_ai(_start(), "애월 한식 매출 2024년 상반기")
    assert [f.contains for f in at.session_state.draft.filters] == ["한식"]
    at = _resubmit(_fix_plan(at))
    assert [f.contains for f in at.session_state.draft.filters] == ["한식"]
    assert any(msg.FILTER_BY_AI in c.value for c in at.caption)  # AI가 넣은 조건이라는 알림도 남음


def test_폼에서_지역을_바꾸면_사용자가_정한_계획으로_보고_안내를_내린다(monkeypatch):
    _fake_submit(monkeypatch, STATUS_PLAN)
    at = _fix_plan(_ask_ai(_start(), "애월 카페 손님 요즘 어때"))
    at.multiselect(key="f_regions").set_value(["한림읍"]).run(timeout=30)
    at = _resubmit(at)
    assert [t.emd_nm for t in at.session_state.draft.targets] == ["한림읍"]
    assert not _notes_shown(at)


def test_폼에서_데이터를_바꾸면_좁히기를_빼고_알린다(monkeypatch):
    _fake_submit(monkeypatch, CENTER_PLAN)
    at = _fix_plan(_ask_ai(_start(), "애월 한식 매출 2024년 상반기"))
    hub = next(o for o in at.selectbox(key="f_metric").options if "유동인구" in o and "방문인구" in o)
    at.selectbox(key="f_metric").set_value(hub).run(timeout=30)
    at = _resubmit(at)
    assert at.session_state.draft.filters == []
    assert any("«일부만 보기» 조건(«한식»)은 뺐어요" in w.value for w in at.warning)
    at.run(timeout=30)  # 한 번만 알림
    assert not any("«일부만 보기» 조건" in w.value for w in at.warning)


def test_새_AI_질문이면_앞_계획의_기억을_버린다(monkeypatch):
    _fake_submit(monkeypatch, STATUS_PLAN)
    at = _fix_plan(_ask_ai(_start(), "애월 카페 손님 요즘 어때"))
    assert "ai_plan" in at.session_state
    next(b for b in at.sidebar.button if b.label == msg.NEW_QUESTION).click().run(timeout=30)
    assert "ai_plan" not in at.session_state and "keep_filters" not in at.session_state


def test_설정에_허브_하루_호출_한도_칸이_있다():
    """증량이 승인되면 이 PC에서 숫자를 바꿈 (2026-11-10). 저장은 .env라 여기서는 칸만 확인."""
    at = _app().run(timeout=30)
    box = next(n for n in at.sidebar.number_input if n.label == msg.SETTING_HUB_QUOTA)
    assert box.value == 1000


def test_재방문_오류는_다른_단계로_넘어가면_지운다():
    """«코드를 적어 주세요»가 분석을 마친 결과 화면까지 남았음 (2026-11-10 패키지 점검 ②)."""
    from oreum.report.revisit import encode, format_code

    at = _app().run(timeout=30)
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert any(msg.REVISIT_EMPTY in e.value for e in at.sidebar.error)
    plan = decode_example()
    at.sidebar.text_input[0].set_value(format_code(encode(plan)))
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert at.session_state.step == "review" and not at.sidebar.error


def decode_example():
    from oreum.report.revisit import decode

    return decode("8G01-D3H3-0GG4-0054")  # 2024 방어축제 (패키지 점검에서 받은 코드)


def test_건너뛰기_링크도_한국어():
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    assert "stSkipToContent" in ui.CSS and "본문으로 건너뛰기" in ui.CSS


def test_빈_날이_있는_지역은_계획_확인과_결과_한계에_같은_말로_알린다(tmp_path, monkeypatch):
    """2025-03-09는 추자면의 «남 10세미만» 칸이 빠진 날. 전에는 그날 43곳을 말없이 다 뺐음 (2026-11-10).
    이제 추자면만 빼고, 사건 기간에 든 날은 한 줄 더 알림. 효과는 막지 않음."""
    from oreum.report.revisit import RevisitPlan, encode, format_code

    monkeypatch.setattr("oreum.pipeline.RUNS_DIR", tmp_path)
    plan = RevisitPlan(
        kind="single", dataset_id="hub:583", metric_id="pop_visit", targets=("50110320",),
        start=date(2025, 3, 8), length=3, rules_version=1, seed=20261120,
    )  # fmt: skip
    at = _app().run(timeout=30)
    at.sidebar.text_input[0].set_value(format_code(encode(plan)))
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    shown = [c.value.replace("\\", "") for c in at.caption if "뺀 날:" in c.value]
    assert len(shown) == 2 and shown[0].startswith("추자면: ") and shown[1].endswith("2025-03-09")
    assert not any(msg.EFFECT_FAIL_TITLE in w.value for w in at.warning) and not at.error  # 막지 않음
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert at.session_state.step == "result" and not at.exception and not at.error
    a = at.session_state.analysis
    assert a.effect is not None and set(shown) <= set(a.notes)  # 보고서 한계도 이 목록
    text = " ".join(x.value.replace("\\", "") for x in [*at.caption, *at.markdown])
    assert msg.STATUS_NO_YOY_GAP.format(emds="추자면") in text and msg.STATUS_NO_YOY not in text


def test_효과_오류의_제목은_현황이_나온다는_뜻으로():
    """결과 화면의 오류는 효과 계산 오류뿐이고 현황은 이어서 나옴.
    «진행할 수 없습니다»는 결과가 아예 없다는 말로 읽혔음."""
    src = (MAIN.parent / "views" / "result.py").read_text(encoding="utf-8")
    assert "st.error(msg.problem(err, msg.EFFECT_FAIL_TITLE))" in src


@pytest.mark.parametrize(("kind", "rain", "want"), [
    ("single", True, msg.PLAN_RAIN_ON), ("single", False, msg.PLAN_RAIN_OFF), ("status", True, None),
])  # fmt: skip
def test_계획_확인에_비_온_날_확인_설정이_보인다(kind, rain, want):
    """전에는 «최대 근거 강함»으로만 짐작할 수 있었음 (2026-11-10 사용자 시험). 현황엔 쓰지 않아 안 보임."""
    from oreum.report.revisit import RevisitPlan, encode, format_code

    plan = RevisitPlan(
        kind=kind, dataset_id="hub:583", metric_id="pop_visit", targets=("50130250",),
        start=date(2024, 11, 28), length=4 if kind == "single" else 1, rules_version=1, seed=20261120,
        rain=rain,
    )  # fmt: skip
    at = _app().run(timeout=30)
    at.sidebar.text_input[0].set_value(format_code(encode(plan)))
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    text = " ".join(c.value.replace("\\", "") for c in at.caption)
    head = msg.PLAN_RAIN.split("{")[0]
    if want is None:
        assert head not in text
    else:
        assert msg.PLAN_RAIN.format(state=want) in text


def test_AI가_비_확인을_빼고_낸_효과_계획도_확인_화면에_켬으로_나온다(monkeypatch):
    """AI 계획 11건 중 6건이 rain_use=false로 와서 상한이 «약함»이었음 (2026-11-16). 코드가 켬."""
    plan = {
        "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
        "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}], "period_range": None,
        "direction": "two", "commercial": False, "rain_use": False, "filters": [],
    }  # fmt: skip
    _fake_submit(monkeypatch, plan)
    at = _ask_ai(_start(), "2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나")
    assert not at.exception and at.session_state.step == "review"
    text = " ".join(c.value.replace("\\", "") for c in at.caption)
    assert msg.PLAN_RAIN.format(state=msg.PLAN_RAIN_ON) in text
    assert msg.CAP_LABEL.format(cap=msg.CAP_TEXT["strong"]) in text
    assert at.session_state.draft.rain.source == "kma_asos"


def test_서버_꺼짐_안내는_보고서_파일이_남는_곳을_알린다():
    js = (MAIN.parents[1] / "packaging" / "server_closed.js").read_text(encoding="utf-8")
    # 다시 켜면 목록엔 이번 것만 보이므로(앞 기록은 첫 화면에서 물음) 안내는 runs 폴더를 가리킴
    assert "runs 폴더" in js and "지난 결과" not in js and "사이드바" not in js


def _old_run(monkeypatch, tmp_path):
    """다른 화면(앞 사람)이 만든 보고서 하나가 남은 상태."""
    from oreum import pipeline
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from oreum.rules import default_rules

    rules = default_rules()
    form = {"kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
            "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
            "period_range": None, "direction": "two", "commercial": False, "rain_use": True}  # fmt: skip
    d = draft_from_form(form, "앞 사람의 질문")
    runs = tmp_path / "runs"
    monkeypatch.setattr(pipeline, "RUNS_DIR", runs)
    pipeline.finish(pipeline.analyze(d, plan_check(d, rules), rules, synthetic=True), rules, run_id="old")
    return runs / "old"


def _old_notice(at) -> str:
    """오른쪽 아래 «전에 만든 보고서» 알림창의 글 (처음에는 한 줄, «자세히»를 누르면 전체 상자).
    없으면 빈 글. 2026-11-16부터 처음에는 한 줄로만 떠서, 지우기·그대로 두기는 펼친 뒤에 누름."""
    lines = [m.value for m in at.main.markdown if 'class="or-notice' in m.value]
    return " ".join([*lines, *(w.value for w in at.warning if "전에 만든 보고서" in w.value)])


def _open_old_notice(at):
    at.button(key="old_runs_more").click().run(timeout=30)
    return at


def test_전에_만든_보고서는_목록에_없고_첫_화면에서_확인_뒤에만_지운다(tmp_path, monkeypatch):
    """센터 PC를 여러 사람이 쓰면 앞 사람의 보고서가 다음 사람 사이드바에 보였음 (2026-11-10).
    저절로 지우면 반출 신청 전 파일을 잃을 수 있어 확인 뒤에만 지움."""
    old = _old_run(monkeypatch, tmp_path)
    at = _app().run(timeout=30)
    assert "전에 만든 보고서 1건" in _old_notice(at)
    assert not [e for e in at.sidebar.expander if e.label.startswith(msg.PAST_RUNS.split(" (")[0])]
    go = _open_old_notice(at).button(key="old_runs_go")
    assert go.disabled  # 확인 상자를 먼저
    at.checkbox(key="old_runs_ok").check().run(timeout=30)
    at.button(key="old_runs_go").click().run(timeout=30)
    assert not old.exists() and not _old_notice(at)


def test_전에_만든_보고서를_그대로_두면_파일은_남고_다시_묻지_않는다(tmp_path, monkeypatch):
    old = _old_run(monkeypatch, tmp_path)
    at = _open_old_notice(_app().run(timeout=30))
    at.button(key="old_runs_keep").click().run(timeout=30)
    assert old.exists() and not _old_notice(at)


def test_만든_보고서_목록은_계획_다시_보기_단추_하나와_끊기지_않는_코드(tmp_path, monkeypatch):
    """«보고서 열기»·«계획 다시 보기» 두 칸이라 글자가 잘렸고(«계획 다시 …»), 코드가 두 줄로 쪼개졌음
    (2026-11-11 사용자 시험). 단추 하나를 폭 전체로, 코드는 제 줄에 끊기지 않게."""
    old = _old_run(monkeypatch, tmp_path)  # 보고서 하나
    at = _app()
    at.session_state["my_runs"] = [old.name]  # 이 화면이 만든 것으로
    at.run(timeout=30)
    (box,) = [e for e in at.sidebar.expander if e.label == msg.PAST_RUNS.format(n=1)]
    labels = [b.label for b in box.button]
    assert labels == [msg.PAST_PLAN]
    assert any('class="or-code"' in m.value for m in box.markdown)
    box.button[0].click().run(timeout=30)
    assert at.session_state.step == "review" and old.exists()


def _center_plan_checked(at):
    """센터 포스 데이터로 애월읍 2025-01~06 현황 계획을 세우고, 받기 화면에서 가상 폴더를 확인한 상태."""
    from oreum.config import SYNTHETIC_DIR

    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(SYNTHETIC_DIR / "center" / "1-19")).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    assert any("12개월 중 12개월 확인" in s.value for s in at.success)
    return at


def test_재방문_코드로_계획을_바꾸면_앞_계획의_센터_파일_확인이_남지_않는다():
    """계획을 바꿔도 앞 계획 기준의 파일 확인 결과(manifest)가 남아, 새 계획에 필요한 달이 폴더에 없어도
    «확인»으로 보이고 분석 단추가 열렸음 (2026-11-11 설계 점검 A4)."""
    from oreum.pipeline import revisit_plan
    from oreum.report.revisit import encode, format_code
    from oreum.rules import default_rules

    at = _center_plan_checked(_start())
    old = at.session_state.draft
    # 같은 데이터·지역인데, 확인한 폴더에 없는 2023년 상반기가 필요한 계획
    period = old.fetch_range.model_copy(update={"start": date(2023, 1, 1), "end": date(2023, 6, 30)})
    other = old.model_copy(update={"fetch_range": period})
    code = format_code(encode(revisit_plan(other, default_rules())))
    at.sidebar.text_input[0].set_value(code)
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert at.session_state.step == "review"
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    assert at.session_state.step == "get"
    assert "manifest" not in at.session_state  # 새 계획으로는 아직 폴더를 확인하지 않음
    assert not any("확인" in s.value and "개월 중" in s.value for s in at.success)
    run = next(b for b in at.button if b.label in (msg.GET_RUN, msg.GET_RUN_PARTIAL))
    assert run.disabled  # 파일을 다시 확인하기 전에는 분석할 수 없음


def _pos_status_plan(at, start, end, folder):
    """센터 포스 데이터로 애월읍 현황 계획을 세우고, 받기 화면에서 폴더를 확인한 상태."""
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(start)
    at.date_input[1].set_value(end)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    at.text_input(key="center_dir").set_value(str(folder)).run(timeout=30)
    next(b for b in at.button if b.label == msg.GET_FOLDER_CHECK).click().run(timeout=30)
    return at


def test_필요한_달의_파일이_하나도_없으면_분석_단추가_잠긴다():
    """폴더에 CSV는 있는데 계획의 달이 하나도 없을 때 «받은 기간만으로 분석»이 열려 있었고,
    누르면 «예상하지 못한 문제»로 끝났음 (2026-11-11 A4를 화면에서 확인하다 발견)."""
    from oreum.config import SYNTHETIC_DIR

    # 가상 폴더에는 2024-01~2025-06만 있음. 2023년 상반기 현황은 2022·2023년 상반기가 필요
    at = _pos_status_plan(_start(), date(2023, 1, 1), date(2023, 6, 30), SYNTHETIC_DIR / "center" / "1-19")
    assert any("12개월 중 0개월 확인" in w.value for w in at.warning)
    assert not any(b.label == msg.GET_RUN_PARTIAL for b in at.button)
    assert next(b for b in at.button if b.label == msg.GET_RUN).disabled
    assert any(msg.GET_NO_MONTHS in c.value for c in at.caption)


def test_보는_기간의_파일이_없으면_까닭을_알린다(tmp_path):
    """전년 파일만 받은 폴더: 확인된 달이 있어 단추는 열리지만 보는 기간에는 자료가 없음.
    «예상하지 못한 문제» 대신 그 기간의 자료가 없다고 알림."""
    import shutil

    from oreum.config import SYNTHETIC_DIR

    for f in (SYNTHETIC_DIR / "center" / "1-19").glob("*_2024*"):
        shutil.copy(f, tmp_path / f.name)
    at = _pos_status_plan(_start(), date(2025, 1, 1), date(2025, 6, 30), tmp_path)
    assert any("12개월 중 6개월 확인" in w.value for w in at.warning)
    next(b for b in at.button if b.label == msg.GET_RUN_PARTIAL).click().run(timeout=60)
    assert not at.exception
    assert at.session_state.step == "get"
    errors = " ".join(e.value for e in at.error)
    assert "보는 기간" in errors and "2025-01-01" in errors and "2025-06-30)의 자료가 없습니다" in errors
    assert "예상하지 못한" not in errors


def test_다른_단계에_다녀와도_센터_폴더_칸이_남는다():
    """폴더 칸은 받기 화면에서만 그려져, 계획 확인에 다녀오면 값이 사라졌음: 확인 결과는 남았는데 칸은
    비어 있고, 계획을 바꾼 뒤에는 경로를 다시 적어야 했음 (2026-11-11 A4를 화면에서 확인하다 발견)."""
    from oreum.config import SYNTHETIC_DIR

    folder = str(SYNTHETIC_DIR / "center" / "1-19")
    at = _center_plan_checked(_start())
    next(b for b in at.button if b.label == msg.BACK_TO_PLAN).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO).click().run(timeout=30)
    assert at.session_state.step == "get"
    assert at.text_input(key="center_dir").value == folder


def test_결과_화면이_지우지_않는_센터_폴더를_알린다():
    """«센터에서 내려받은 CSV 폴더(…)는 오름이 지우지 않습니다» 안내가 한 번도 나오지 않았음:
    결과 화면에서는 폴더 칸이 그려지지 않아 그 값이 이미 사라진 뒤였음."""
    from oreum.config import SYNTHETIC_DIR

    folder = str(SYNTHETIC_DIR / "center" / "1-19")
    at = _center_plan_checked(_start())
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    # 가상 CSV를 실제로 읽었는데 «가상 데이터로 미리 보는 중»이라고 나왔음 (2026-11-16)
    assert [i.value for i in at.info if "가상" in i.value] == [msg.SYNTHETIC_CSV]
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    assert any(msg.LEAVE_CSV.format(path=folder) in c.value for c in at.caption)
    at.run(timeout=30)  # 다시 그려져도 남음
    assert any(msg.LEAVE_CSV.format(path=folder) in c.value for c in at.caption)


def test_이번_결과를_지우면_첫_화면으로_간다():
    """파일만 지우고 결과 화면이 그대로라, 떠나기 전인데 수치가 화면에 남았음 (2026-11-16)."""
    at = _center_plan_checked(_start())
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    run_dir = at.session_state.render.files[0].parent
    assert run_dir.is_dir()
    at.checkbox(key="leave_ok").check().run(timeout=30)
    next(b for b in at.button if b.label == msg.LEAVE_GO).click().run(timeout=30)
    assert not at.exception and not run_dir.exists()
    assert at.session_state.step == "ask" and "analysis" not in at.session_state
    assert any("지웠어요" in t.value for t in at.toast)  # 지웠다는 알림은 첫 화면에서 한 번
    assert not any(b.label == msg.LEAVE_GO for b in at.button)


def test_만든_파일_가운데_보고서에만_열기_단추가_있다(monkeypatch):
    """그림·표·실행 기록까지 줄마다 «열기»가 있었는데 «폴더 열기»와 겹쳤음 (2026-11-16)."""
    import os

    opened = []
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)  # Linux(CI)에는 없는 함수
    at = _center_plan_checked(_start())
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    files = at.session_state.render.files
    assert len(files) > 2  # 보고서 말고도 그림·기록이 있음
    opens = [b for b in at.button if b.label == msg.FILE_OPEN]
    assert len(opens) == 2 and any(b.label == msg.FOLDER_OPEN for b in at.button)  # 보고서 docx와 pdf
    for i in range(2):  # 누를 때마다 새로 찾음 (앞에서 누른 단추 객체는 눌린 채로 남음)
        [b for b in at.button if b.label == msg.FILE_OPEN][i].click().run(timeout=30)
    assert [p.name for p in opened] == ["report.docx", "report.pdf"]


def test_올린_파일은_화면마다_따로_보관한다():
    """올린 파일을 프로세스 한 곳에 두어, 다른 브라우저 화면이 계획을 세우면 내가 올린 파일이 지워졌음
    (2026-11-11 «이용 마치기»를 만들기 전에 두 화면으로 돌려 보다 발견). 화면(session)마다 따로 둠."""
    from oreum.data import ingest

    a, b = _start(), _start()
    assert a.session_state.uploads is not b.session_state.uploads
    a.session_state.uploads["upload://x/a.csv"] = b"a"  # 가 화면이 올린 파일
    pos = next(o for o in b.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    b.selectbox[0].set_value(pos)
    b.radio(key="f_kind").set_value("status").run(timeout=30)
    b.multiselect[0].set_value(["애월읍"])
    next(x for x in b.button if x.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert b.session_state.step == "review"
    assert a.session_state.uploads == {"upload://x/a.csv": b"a"}  # 나 화면이 계획을 세워도 남음
    assert not ingest._UPLOADS  # 화면 밖(프로세스 공용)에는 두지 않음


def test_만든_보고서_목록은_그_화면에서_만든_것만_보인다():
    """서버를 켜 둔 채 사람이 바뀌면(다른 브라우저 화면) 앞 사람이 만든 보고서 목록·재방문 코드가 보였음
    (2026-11-11 두 화면으로 돌려 보다 발견). 다음 사람에게는 목록 대신 «전에 만든 보고서» 안내로 물음."""
    head = msg.PAST_RUNS.split(" (")[0]

    def listed(at):
        return [e.label for e in at.sidebar.expander if e.label.startswith(head)]

    a = _center_plan_checked(_start())
    next(b for b in a.button if b.label == msg.GET_RUN).click().run(timeout=60)
    next(b for b in a.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    a.run(timeout=30)
    assert listed(a) == [msg.PAST_RUNS.format(n=1)]
    b = _app().run(timeout=30)  # 다음 사람의 화면
    assert listed(b) == []
    assert "전에 만든 보고서 1건" in _old_notice(b)
    # 같은 사람이 «새 질문»을 눌러도 제 목록은 남고, 제가 만든 것을 «전에 만든 보고서»로 묻지 않음
    next(x for x in a.sidebar.button if x.label == msg.NEW_QUESTION).click().run(timeout=30)
    assert a.session_state.step == "ask"
    assert listed(a) == [msg.PAST_RUNS.format(n=1)]
    assert not _old_notice(a)


def test_전에_만든_보고서를_그대로_두면_새_질문_뒤에도_다시_묻지_않는다(tmp_path, monkeypatch):
    """«그대로 두기»는 이 화면에서 다시 묻지 않는다는 뜻인데, «새 질문»을 누를 때마다 다시 물었음."""
    _old_run(monkeypatch, tmp_path)
    at = _open_old_notice(_app().run(timeout=30))
    at.button(key="old_runs_keep").click().run(timeout=30)
    next(x for x in at.sidebar.button if x.label == msg.NEW_QUESTION).click().run(timeout=30)
    assert not _old_notice(at)


def _made_report():
    """센터 포스 현황으로 보고서 하나를 만든 화면과 그 결과 폴더."""
    from oreum import pipeline

    at = _center_plan_checked(_start())
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    at.run(timeout=30)
    (name,) = at.session_state.my_runs
    return at, pipeline.RUNS_DIR / name


def test_이용_마치기는_화면을_비우고_보고서는_확인해야만_지운다():
    """서버를 켜 둔 채 다음 사람에게 넘길 때 (2026-11-11 여러 이용자 대책). 확인 없이 누르면 파일은 남고,
    다음 사람의 화면은 «전에 만든 보고서» 안내를 봄.

    칸의 값(재방문 코드, 스위치)은 브라우저가 따로 들고 있어, 상태를 지운 뒤 화면을 새로 엶
    (실제 서버에서만 보이는 문제라 여기서는 새로 여는 스크립트가 나갔는지만 봄)."""
    at, run_dir = _made_report()
    at.session_state.uploads["upload://x/a.csv"] = b"a"
    store = at.session_state.uploads
    at.button(key="end_use_go").click().run(timeout=30)
    assert any("window.location.replace" in h.proto.body for h in at.sidebar.get("html"))
    for k in ("draft", "check", "analysis", "render", "manifest", "my_runs", "center_folder", "uploads"):
        assert k not in at.session_state, k  # 이 화면에 남은 것이 없음
    assert store == {}  # 올린 파일도 비움
    assert run_dir.is_dir()  # 지워도 된다고 하지 않았으므로 남김
    nxt = _app().run(timeout=30)  # 새로 열린 화면 (다음 사람)
    assert not [e for e in nxt.sidebar.expander if e.label.startswith(msg.PAST_RUNS.split(" (")[0])]
    assert "전에 만든 보고서 1건" in _old_notice(nxt)


def test_이용_마치기에서_확인하면_내가_만든_보고서만_지운다(tmp_path, monkeypatch):
    other = _old_run(monkeypatch, tmp_path)  # 다른 사람이 만든 것
    at, run_dir = _made_report()
    assert msg.END_USE_RUNS.format(n=1) in " ".join(c.value for c in at.sidebar.caption)
    at.checkbox(key="end_use_delete").check().run(timeout=30)
    at.button(key="end_use_go").click().run(timeout=30)
    assert "my_runs" not in at.session_state
    assert not run_dir.exists() and other.is_dir()


def test_이용_마치기_뒤_새로_열린_화면이_마쳤다고_알린다():
    at = _app()
    at.query_params["ended"] = "1.5"
    at.run(timeout=30)
    assert [t.value for t in at.toast] == [msg.END_USE_DONE_RUNS.format(n=1, files=5)]
    assert "ended" not in at.query_params


def test_이용_마치기는_AI_키를_건드리지_않는다():
    """키는 센터 담당자가 넣는 것이라 이용자가 바뀌어도 남김 (지우기는 따로)."""
    from oreum.config import read_env, write_env

    write_env("JEJU_HUB_KEY", "test-hub-key")
    at = _start()
    at.button(key="end_use_go").click().run(timeout=30)
    assert read_env("JEJU_HUB_KEY") == "test-hub-key"


def test_키_지우기는_확인한_뒤에만_저장된_키를_모두_지운다():
    """센터 담당자가 PC를 반납하거나 넘길 때 (2026-11-11 여러 이용자 대책). 허브 한도 숫자는 남김.
    암호를 정하기 전에 글자 그대로 저장된 키는 암호 없이 지웁니다 (지킬 암호가 아직 없음)."""
    from oreum.config import read_env, write_env

    write_env("OPENAI_API_KEY", "abcd-openai-test")
    write_env("JEJU_HUB_KEY", "abcd-hub-test")
    write_env("JEJU_HUB_QUOTA_POP", "20000")
    at = _app().run(timeout=30)
    assert at.sidebar.button(key="keys_remove_go").disabled  # 확인 전에는 잠김
    assert msg.KEYS_REMOVE_OK.format(n=2) == at.sidebar.checkbox(key="keys_remove_ok").label
    at.sidebar.checkbox(key="keys_remove_ok").check().run(timeout=30)
    at.sidebar.button(key="keys_remove_go").click().run(timeout=30)
    assert not at.exception
    assert read_env("OPENAI_API_KEY") is None and read_env("JEJU_HUB_KEY") is None
    assert read_env("JEJU_HUB_QUOTA_POP") == "20000"
    assert any(msg.KEYS_REMOVE_DONE.format(n=2) in s.value for s in at.sidebar.success)
    assert not [b for b in at.sidebar.button if b.key == "keys_remove_go"]  # 지울 키가 없으면 단추도 없음
    at.run(timeout=30)
    assert not at.sidebar.success  # 다른 걸 누르면 안내는 사라짐


def test_저장된_키가_없으면_키_지우기가_보이지_않는다():
    at = _app().run(timeout=30)
    assert not [b for b in at.sidebar.button if b.key == "keys_remove_go"]
    assert not [c for c in at.sidebar.checkbox if c.key == "keys_remove_ok"]


def test_한글과_공백과_괄호가_든_경로에서도_읽고_보고서를_만든다(tmp_path, monkeypatch):
    """요구사항 NFR-03. 2026-11-11 패키지를 «경로 시험 (1)» 폴더에 풀어 start.bat으로 켜고, 센터 CSV도
    «센터 자료 (복사본)» 폴더에 두고 보고서까지 만들어 확인한 것을 시험으로 남김 (start.bat 자체는
    Windows에서만 돌아 패키지 점검표 1번에서 손으로 봄)."""
    import shutil

    from oreum import pipeline
    from oreum.config import SYNTHETIC_DIR

    folder = tmp_path / "센터 자료 (복사본)"
    shutil.copytree(SYNTHETIC_DIR / "center" / "1-19", folder)
    runs = tmp_path / "오름 결과 (1)" / "runs"
    monkeypatch.setattr(pipeline, "RUNS_DIR", runs)
    at = _pos_status_plan(_start(), date(2025, 1, 1), date(2025, 6, 30), folder)
    assert any("12개월 중 12개월 확인" in s.value for s in at.success)
    next(b for b in at.button if b.label == msg.GET_RUN).click().run(timeout=60)
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    assert not at.exception
    (run_dir,) = runs.iterdir()
    assert (run_dir / "report.docx").stat().st_size > 0
    assert list((run_dir / "figures").glob("*.png"))


def test_AI_연결이_막히면_까닭을_알리고_폼으로_이어간다(monkeypatch):
    """전에는 키가 틀려도 인터넷이 막혀도 «AI가 계획을 마치지 못해»뿐이었음 (2026-11-11 설계 점검 B3)."""

    class APIConnectionError(Exception):
        pass

    class Fake:
        def __init__(self):
            self.messages = self

        def create(self, **_):
            raise APIConnectionError("Connection error.")

    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: Fake())
    at = _app().run(timeout=30)
    at.text_area(key="question").set_value("방어축제 효과 있었어?")
    next(b for b in at.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    assert not at.exception
    warned = " ".join(w.value for w in at.warning)
    assert msg.PLAN_FAIL["LLM_OFFLINE"] in warned and "입력 폼으로 이어가요" in warned
    assert "Connection error" not in warned  # 오류 원문은 화면에 내지 않음
    assert any(b.label == msg.FORM_SUBMIT for b in at.button)  # 폼으로 이어감
    at.run(timeout=30)  # 다시 그려져도 남음 (전에는 작업이 끝나며 다시 그릴 때 사라져 한 번도 안 보였음)
    assert msg.PLAN_FAIL["LLM_OFFLINE"] in " ".join(w.value for w in at.warning)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert at.session_state.step == "review" and "plan_fail" not in at.session_state  # 계획이 정해지면 끝


def _streamlit_names_in_our_css() -> set[str]:
    """오름의 CSS·스크립트가 기대는 Streamlit 내부 이름 (data-testid 값과 .st로 시작하는 클래스)."""
    import re
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    src = ui.CSS + "".join(
        (MAIN.parents[1] / "packaging" / f).read_text(encoding="utf-8")
        for f in ("first_load.css", "server_closed.js", "loading.html")
    )
    names = set(re.findall(r"data-testid=[\"']([^\"']+)[\"']", src))
    names |= set(re.findall(r"\.(st[A-Z][A-Za-z]+|block-container)\b", ui.CSS))
    return names


def test_CSS가_기대는_Streamlit_내부_이름이_지금_화면_파일에_있다():
    """Streamlit이 이름을 바꾸면 CSS 규칙이 말없이 죽음. stVerticalBlockBorderWrapper 규칙이 그렇게 죽었음
    (2026-11-11 설계 점검 B1: 내부 이름 15종에 잡는 시험은 1개뿐). 설치된 Streamlit의 화면 파일과 대조함.
    «stBaseButton-secondary»처럼 화면 파일이 이어 붙여 만드는 이름은 앞부분(stBaseButton-)으로 찾음."""
    import streamlit

    bundle = "".join(
        f.read_text(encoding="utf-8", errors="ignore")
        for f in (Path(streamlit.__file__).parent / "static" / "static" / "js").glob("*.js")
    )
    names = _streamlit_names_in_our_css()
    assert len(names) >= 10, names  # 뽑는 식이 깨져 빈 목록으로 통과하지 않게
    gone = sorted(
        n for n in names if n not in bundle and not ("-" in n and n.rsplit("-", 1)[0] + "-${" in bundle)
    )
    assert not gone, f"Streamlit {streamlit.__version__} 화면 파일에 없는 이름: {gone}"


def test_통째로_가린_부품에_딸린_CSS_규칙을_두지_않는다():
    """«InputInstructions»를 display: none으로 가려 놓고(2026-11-05), 그 안의 영어 안내를 한국어로 바꾸는 규칙
    4줄을 뒤에 더해(2026-11-10) 아무 일도 하지 않는 규칙이 남아 있었음 (실제 서버에서 확인: 늘 가려짐)."""
    import re
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", ui.CSS.split("<style>")[1])
    hidden = [
        sel.strip()
        for sel, body in rules
        if re.fullmatch(r"\[data-testid=\"\w+\"\]", sel.split("*/")[-1].strip()) and "display: none" in body
    ]
    hidden = [h.split("*/")[-1].strip() for h in hidden]
    assert '[data-testid="InputInstructions"]' in hidden
    dead = [sel.strip() for sel, _ in rules for h in hidden if h in sel and sel.split("*/")[-1].strip() != h]
    assert not dead, dead


def test_표와_그림의_영어_도구_단추를_가린다():
    """표·그림에 마우스를 올리면 «Show/hide columns», «Download as CSV», «Search», «Fullscreen»이 영어로 떴음
    (2026-11-12 실측). CSS로는 그 글자를 바꿀 수 없어 도구 막대를 통째로 가림. 조회표는 화면의 내려받기
    단추로 받음. Streamlit이 이 이름을 바꾸면 «내부 이름» 시험이 잡음."""
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    assert '[data-testid="stElementToolbar"] {display: none;}' in ui.CSS


def test_시작한_뒤에는_새로고침해도_소개로_돌아가지_않는다():
    """새로고침하면 소개 화면으로 돌아갔음 (2026-11-15 사용자 제보). 시작했다는 표시를 주소에 남겨
    새 화면(session)이 묻기부터 열림. 주소를 새로 열면 표시가 없어 소개부터."""
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert at.session_state.step == "landing" and "started" not in at.query_params
    at.button(key="landing_start").click().run(timeout=30)
    assert at.session_state.step == "ask" and at.query_params["started"] == "1"
    again = AppTest.from_file(str(MAIN))  # 새로고침: 화면 상태는 비고 주소만 그대로
    again.query_params["started"] = "1"
    again.run(timeout=30)
    assert not again.exception and again.session_state.step == "ask"


def test_소개_화면이_먼저_뜨고_시작하기로_묻기에_간다():
    """화면을 열 때마다 소개부터 (2026-11-15 사용자 요청). 소개에는 사이드바·단계 막대가 없고,
    «다 그렸음» 표시는 여기서도 맨 위라 패키지 첫 화면 가림막이 걷힘."""
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert not at.exception and at.session_state.step == "landing"
    values = [m.value for m in at.main.markdown]
    assert values.index(ui.READY) == 1
    page = "".join(values)
    assert msg.LANDING_TITLE.replace(", ", ",<br>") in page and msg.LANDING_EXAMPLE_ROWS[1][1] in page
    assert all(line in page for line in msg.LANDING_FOOTER)
    assert 'class="or-steps"' not in page and len(at.sidebar) == 0
    assert [b.label for b in at.button] == [msg.LANDING_START, msg.LANDING_START]
    at.button(key="landing_start").click().run(timeout=30)
    assert not at.exception and at.session_state.step == "ask"
    assert [t.key for t in at.text_area] == ["question"]


def test_머리글_오름_소개로_다시_보고_있던_단계로_돌아온다():
    at = _app().run(timeout=30)
    at.button(key="to_landing").click().run(timeout=30)
    assert not at.exception and at.session_state.step == "landing"
    at.button(key="landing_start_end").click().run(timeout=30)
    assert not at.exception and at.session_state.step == "ask"


def test_소개_예시_결과는_실제로_돌린_결과와_같다():
    """소개 화면의 예시 카드 숫자가 판정 규칙·데이터가 바뀐 뒤에도 실제 결과와 어긋나지 않게."""
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views.result import glance_rows

    from oreum.pipeline import analyze
    from oreum.plan.check import plan_check
    from oreum.plan.form import draft_from_form
    from oreum.rules import default_rules

    rules = default_rules()
    form = {
        "kind": "single", "metric_id": "pop_visit", "dataset_ids": ["hub:583"], "period": "D",
        "targets": [{"emd_nm": "대정읍", "start": "2024-11-28", "end": "2024-12-01"}],
        "period_range": None, "direction": "two", "commercial": False, "rain_use": True,
    }  # fmt: skip
    assert "2024.11.28~12.1 대정읍 방어축제" in msg.ASK_EXAMPLES[msg.LANDING_EXAMPLE]
    d = draft_from_form(form, msg.ASK_EXAMPLES[msg.LANDING_EXAMPLE])
    a = analyze(d, plan_check(d, rules), rules)
    rows = {label: text for label, text, _ in glance_rows(a)}
    assert a.effect.verdict == "strong"  # 카드의 배지 색·글자는 «근거 강함»으로 그림
    assert [(label, rows[label]) for label, _ in msg.LANDING_EXAMPLE_ROWS] == list(msg.LANDING_EXAMPLE_ROWS)
    assert a.effect.n_placebo == msg.LANDING_EXAMPLE_PLACEBO


# ---------------------------------------------------------------- 영리 체크 (2026-11-16)


def _pos_form(at):
    pos = next(o for o in at.selectbox[0].options if "외식업 포스 이용 현황(읍면동): 총매출액" in o)
    at.selectbox[0].set_value(pos)
    at.radio(key="f_kind").set_value("status").run(timeout=30)
    at.multiselect[0].set_value(["애월읍"])
    at.date_input[0].set_value(date(2025, 1, 1))
    at.date_input[1].set_value(date(2025, 6, 30))
    return at


def test_영리를_체크하면_폼으로_세운_계획에_들어가고_센터_데이터면_알린다():
    at = _pos_form(_start())
    assert not any("활용 목적" in r.label for r in at.radio)  # 고르나 마나였던 세 가지 선택은 없앰
    at.checkbox(key="commercial").check()
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert at.session_state.step == "review" and at.session_state.draft.commercial
    assert "COMMERCIAL_R" in [p.code for p in at.session_state.check.problems]
    shown = " ".join(x.value for x in [*at.warning, *at.caption, *at.markdown, *at.info])
    assert "제공기관 협의" in shown  # 계획 확인 화면에 보임


def test_영리를_체크하지_않으면_계획에_들어가지_않는다():
    at = _pos_form(_start())
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.session_state.draft.commercial
    assert "COMMERCIAL_R" not in [p.code for p in at.session_state.check.problems]


def test_계획_고치기를_거쳐도_영리_체크가_계획과_어긋나지_않는다():
    """체크 값이 계획과 따로 놀면, 다음 단계(계획 확인·재방문 코드)가 사용자가 고른 것과 달라짐."""
    at = _pos_form(_start())
    at.checkbox(key="commercial").check()
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=30)
    assert at.session_state.step == "ask" and at.checkbox(key="commercial").value  # 영리 계획 → 체크된 채
    at.checkbox(key="commercial").uncheck()
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.session_state.draft.commercial
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=30)
    assert not at.checkbox(key="commercial").value  # 비영리 계획 → 체크 풀린 채 (전에는 켜진 채 남았음)


def test_영리를_체크하고_AI에_물으면_AI가_빠뜨려도_계획에_들어간다(monkeypatch):
    """사용자가 직접 고른 값을 AI의 답에 맡기지 않음. AI에는 머리말로 알림."""
    from types import SimpleNamespace as NS

    plan = {"kind": "status", "metric_id": "pos_amt", "dataset_ids": ["center:1-19"], "period": "M",
            "targets": [{"emd_nm": "애월읍", "start": "2025-01-01", "end": "2025-06-30"}],
            "period_range": None, "direction": "two", "commercial": False, "rain_use": False}  # fmt: skip
    heads = []

    class Fake:
        def __init__(self):
            self.messages = self

        def create(self, **kw):
            heads.append(kw["messages"][0]["content"])
            tool = NS(type="tool_use", id="p1", name="submit_plan", input=plan)
            return NS(content=[tool], stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))

    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: Fake())
    at = _start()
    at.text_area(key="question").set_value("애월읍 외식업 매출 2025년 상반기 추이")
    at.checkbox(key="commercial").check()
    next(b for b in at.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "review"
    assert f"활용 목적: {msg.ASK_COMMERCIAL_AI}" in heads[0]
    assert at.session_state.draft.commercial  # 가짜 AI는 false로 냈음
    assert "COMMERCIAL_R" in [p.code for p in at.session_state.check.problems]
    # 체크하지 않으면 머리말에 활용 목적 줄이 없고, 계획도 AI가 낸 그대로
    heads.clear()
    at2 = _start()
    at2.text_area(key="question").set_value("애월읍 외식업 매출 2025년 상반기 추이")
    next(b for b in at2.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    assert "활용 목적" not in heads[0] and not at2.session_state.draft.commercial


# ---------------------------------------------------------------- 화면 흐름 (2026-11-16): 소개를 거쳐 들어옴
# 위의 시험은 _app()이 묻기부터 열어 소개 화면을 건너뜀. 실제로 들어오는 길에서만 나는 문제를 여기서 봄.


def _enter() -> AppTest:
    """실제로 들어오는 길: 주소를 새로 열어 소개 화면 → «시작하기» → 묻기."""
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert at.session_state.step == "landing"
    at.button(key="landing_start").click().run(timeout=30)
    assert not at.exception and at.session_state.step == "ask"
    return at


def _round_trip(at) -> AppTest:
    """머리글 «오름 소개» → «시작하기»로 있던 단계에 돌아옴."""
    step = at.session_state.step
    at.button(key="to_landing").click().run(timeout=30)
    assert not at.exception and at.session_state.step == "landing" and len(at.sidebar) == 0
    at.button(key="landing_start").click().run(timeout=30)
    assert not at.exception and at.session_state.step == step
    return at


def _sent(widget) -> bool:
    """서버가 이 칸의 값을 브라우저에 내려보냈는가.

    소개 화면에서는 칸이 그려지지 않아 브라우저가 칸의 값을 잊음. 돌아와 다시 그릴 때 서버가 값을 내려보내지
    않으면 브라우저는 기본값(꺼짐·빈 칸)을 보여 주고, 다음에 무엇을 누를 때 그 기본값을 서버로 보냄.
    AppTest는 서버 쪽 값만 보므로 값이 같아 보임 → 내려보냈다는 표시(set_value)까지 봄."""
    return bool(widget.proto.set_value)


def _html(at) -> str:
    return "".join(h.proto.body for h in at.main.get("html"))


def _ui():
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import ui

    return ui


def test_소개로_들어와_시작하기를_눌러_폼으로_계획_확인까지():
    at = _enter()
    assert at.query_params["started"] == "1" and len(at.sidebar) > 0
    at.text_area(key="question").set_value("대정읍 방어축제 때 방문이 늘었나")
    at.selectbox(key="f_one").set_value("대정읍")
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "review"
    assert at.subheader[0].value == msg.REVIEW_TITLE
    assert at.session_state.draft.question == "대정읍 방어축제 때 방문이 늘었나"
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert not at.exception and at.session_state.step == "result"


def test_소개에_다녀와도_묻기_화면의_설정과_입력이_남는다():
    """«가상 데이터로 미리 보기»를 켜고 «오름 소개» → «시작하기»로 돌아오면 스위치가 꺼져 있었고, 그대로
    진행하면 센터 CSV를 요구했음 (2026-11-16 브라우저에서 재현). 허브 보충·모델·질문·영리·폼 칸도 같은 꼴."""
    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True)
    at.sidebar.toggle(key="allow_network").set_value(True)
    models = at.sidebar.selectbox(key="model").options
    at.sidebar.selectbox(key="model").select_index(len(models) - 1)
    at.text_area(key="question").set_value("애월읍 추석 연휴 방문")
    at.checkbox(key="commercial").check()
    at.selectbox(key="f_one").set_value("애월읍")
    at.date_input(key="f_start").set_value(date(2024, 9, 14))
    at.date_input(key="f_end").set_value(date(2024, 9, 18)).run(timeout=30)
    model = at.session_state.model
    _round_trip(at)
    want = {
        "synthetic": True, "allow_network": True, "model": model, "question": "애월읍 추석 연휴 방문",
        "commercial": True, "f_one": "애월읍", "f_start": date(2024, 9, 14), "f_end": date(2024, 9, 18),
    }  # fmt: skip
    for key, value in want.items():
        (w,) = [x for x in [*at.sidebar, *at.main] if getattr(x, "key", None) == key]
        assert w.value == value, key
        assert _sent(w), key  # 브라우저는 제 값을 잊었으므로 서버가 내려보내야 보임
    # 돌아온 뒤 그대로 진행하면 가상 데이터로 바로 분석 (센터 CSV를 요구하지 않음)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert at.session_state.step == "review" and at.session_state.draft.commercial
    assert at.session_state.draft.targets[0].emd_nm == "애월읍"
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert at.session_state.step == "result" and at.session_state.analysis.synthetic


@pytest.mark.parametrize("step", ["review", "result"])
def test_소개에_다녀와도_계획_확인과_결과_단계의_설정과_계획이_남는다(step):
    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True)
    at.sidebar.toggle(key="allow_network").set_value(True)
    at.text_area(key="question").set_value("대정읍 방어축제")
    at.checkbox(key="commercial").check()
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    if step == "result":
        next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert at.session_state.step == step
    draft = at.session_state.draft
    _round_trip(at)
    for key in ("synthetic", "allow_network"):
        assert at.sidebar.toggle(key=key).value and _sent(at.sidebar.toggle(key=key)), key
    assert at.session_state.draft == draft
    if step == "result":
        assert at.session_state.analysis.synthetic
        return
    # 계획 확인에서 «계획 고치기»로 가면 질문·영리·폼 값이 계획 그대로
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=30)
    assert at.text_area(key="question").value == "대정읍 방어축제" and at.checkbox(key="commercial").value
    assert at.selectbox(key="f_one").value == "대정읍" and at.sidebar.toggle(key="synthetic").value


def test_소개에_다녀와도_남길_칸과_남기지_않을_칸이_모두_정해져_있다():
    """소개 화면에 다녀오면 칸의 값이 사라지는 문제를 칸 하나씩 고치지 않게 (2026-11-16).
    화면에 key를 붙인 칸은 «남김»(views/state.py의 KEEP_KEYS·KEEP_PREFIXES)이거나 아래 «남기지 않음»이어야 함.
    새 칸을 만들면 여기서 걸리므로 어느 쪽인지 정하게 됨."""
    import re
    import sys

    sys.path.insert(0, str(MAIN.parent))
    from views import state

    not_kept = {
        # 단추 (값이 없음)
        "help", "intro_ok", "to_landing", "landing_start", "landing_start_end", "end_use_go", "revisit_go",
        "keys_remove_go", "lock_change_go", "lock_relock", "lock_set", "lock_unlock", "old_runs_go",
        "old_runs_keep", "old_runs_more", "old_runs_less", "open_dir", "back_get", "back_result",
            "back_to_ai", "upload_clear",
        "ex_", "opt_", "open_", "past_plan_", "save_", "map_go_",
        # 지우기 전 확인 칸: 다녀오면 체크가 풀려 있는 쪽이 안전함
        "clear_ok", "leave_ok", "old_runs_ok", "end_use_delete", "keys_remove_ok",
        # 암호·키: 화면에 남기지 않음
        "lock_pw", "lock_new", "lock_again", "lock_change", "key_",
        # 값이 이 PC의 설정 파일에 있는 칸, 브라우저만 들고 있는 파일 칸
        "hub_quota_pop", "center_upload_",
        # 칸이 아니라 이름 붙인 상자
        "or_land_hero", "or_land_end", "or_notice", "or_notice_mini", "or_ask_box", "or_note", "or_made",
    }  # fmt: skip
    src = "".join(p.read_text(encoding="utf-8") for p in MAIN.parent.rglob("*.py"))
    keys = set(re.findall(r"""key=f?["']([a-z_]+)""", src))
    keys |= set(re.findall(r"""_(?:back_button|start)\(["']([a-z_]+)""", src))
    assert len(keys) >= 40, keys  # 뽑는 식이 깨져 빈 목록으로 통과하지 않게
    kept = {k for k in keys if k in state.KEEP_KEYS or k in state.KEEP_PREFIXES}
    assert {"synthetic", "allow_network", "model", "question", "commercial", "f_metric", "st_"} <= kept
    undecided = sorted(keys - kept - not_kept)
    assert not undecided, f"소개에 다녀온 뒤 남길지 정하지 않은 칸: {undecided}"
    assert not kept & not_kept


def test_이용_마치기_뒤에는_소개_화면과_알림_하나만_보인다():
    """«이용 마치기»가 새로 연 화면의 실제 상태: 주소에 시작 표시가 없어 소개부터, 사이드바 없이."""
    at = AppTest.from_file(str(MAIN))
    at.query_params["ended"] = "1"
    at.run(timeout=30)
    assert not at.exception and at.session_state.step == "landing"
    assert [t.value for t in at.toast] == [msg.END_USE_DONE]
    assert len(at.sidebar) == 0 and "ended" not in at.query_params and "started" not in at.query_params
    assert [b.label for b in at.button] == [msg.LANDING_START, msg.LANDING_START]


def test_브라우저_뒤로_가기로_주소의_시작_표시가_사라지면_소개로_간다():
    """«뒤로»를 눌러도 주소에 표시만 다시 붙고 화면은 그대로였음 (2026-11-16).
    머리글 «오름 소개»와 같게: 칸의 값을 남기고, «시작하기»로 있던 단계에 돌아옴."""
    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert at.session_state.step == "review"
    del at.query_params["started"]  # 브라우저 «뒤로»
    at.run(timeout=30)
    assert not at.exception and at.session_state.step == "landing" and len(at.sidebar) == 0
    assert "started" not in at.query_params
    at.button(key="landing_start").click().run(timeout=30)
    assert at.session_state.step == "review" and at.query_params["started"] == "1"
    assert at.sidebar.toggle(key="synthetic").value and _sent(at.sidebar.toggle(key="synthetic"))


def test_작업_중에는_뒤로_가기로도_소개에_가지_않는다():
    at = _enter()
    at.session_state["job"] = {"name": "report"}  # 묻기 화면에서는 돌지 않는 일 → 계속 «작업 중»
    del at.query_params["started"]
    at.run(timeout=30)
    assert at.session_state.step == "ask" and at.query_params["started"] == "1"


def test_작업_중에는_오름_소개_단추가_잠긴다():
    """AI 계획·분석·보고서가 도는 동안 누르면 하던 일이 끊겼음 (2026-11-16). 다른 단추처럼 잠금."""
    at = _enter()
    assert not at.button(key="to_landing").disabled
    at.session_state["job"] = {"name": "report"}
    at.run(timeout=30)
    assert at.button(key="to_landing").disabled


def _revisit_code() -> str:
    from oreum.report.revisit import RevisitPlan, encode, format_code

    plan = RevisitPlan(
        kind="single", dataset_id="hub:583", metric_id="pop_visit", targets=("50130250",),
        start=date(2024, 11, 28), length=4, rules_version=1, seed=20261120,
    )  # fmt: skip
    return format_code(encode(plan))


def test_재방문_코드를_불러온_뒤와_새_질문_뒤에는_코드_칸이_빈다():
    """불러온 뒤에도, «새 질문» 뒤에도 사이드바 칸에 예전 코드가 남아 있었음 (2026-11-16)."""
    at = _enter()
    at.sidebar.text_input[0].set_value(_revisit_code())
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "review"
    assert at.sidebar.text_input[0].value == "" and _sent(at.sidebar.text_input[0])
    at.sidebar.text_input[0].set_value("2800-1NZZ-ZSRH-G800-0000-0816-MMG0-00EK")  # 틀린 코드는 남김
    next(b for b in at.sidebar.button if b.label == msg.SIDEBAR_REVISIT_GO).click().run(timeout=30)
    assert at.sidebar.text_input[0].value.startswith("2800-") and len(at.sidebar.error) == 1
    next(b for b in at.sidebar.button if b.label == msg.NEW_QUESTION).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "ask"
    assert at.sidebar.text_input[0].value == "" and _sent(at.sidebar.text_input[0])


def test_새_질문_뒤에는_가상_미리_보기가_꺼지고_알린다():
    """가상 결과를 본 뒤 «새 질문»을 눌러도 스위치가 켜진 채라, 다음 결과를 진짜로 오해할 수 있었음."""
    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True).run(timeout=30)
    next(b for b in at.sidebar.button if b.label == msg.NEW_QUESTION).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "ask"
    toggle = at.sidebar.toggle(key="synthetic")
    assert toggle.value is False and _sent(toggle)  # 브라우저에 남은 «켜짐»을 서버가 꺼서 내려보냄
    assert [t.value for t in at.toast] == [msg.SYNTHETIC_TURNED_OFF]
    at.run(timeout=30)
    assert not at.toast  # 한 번만
    next(b for b in at.sidebar.button if b.label == msg.NEW_QUESTION).click().run(timeout=30)
    assert not at.toast  # 꺼져 있었으면 알리지 않음


def test_이번_결과를_지운_뒤에는_가상_미리_보기가_꺼지고_알린다():
    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    next(b for b in at.button if b.label == msg.MAKE_REPORT).click().run(timeout=60)
    at.checkbox(key="leave_ok").check().run(timeout=30)
    next(b for b in at.button if b.label == msg.LEAVE_GO).click().run(timeout=30)
    assert not at.exception and at.session_state.step == "ask"
    toggle = at.sidebar.toggle(key="synthetic")
    assert toggle.value is False and _sent(toggle)
    toasts = [t.value for t in at.toast]
    assert msg.SYNTHETIC_TURNED_OFF in toasts and any("지웠어요" in t for t in toasts)


def test_단계가_바뀐_실행에서만_화면을_맨_위로_올린다():
    """소개 화면 아래쪽 «시작하기»를 누르면 묻기 화면이 가운데부터 보였음 (2026-11-16).
    스크롤되는 곳은 Streamlit의 stMain. 같은 단계에서 다시 그릴 때는 건드리지 않음 (보던 자리를 잃지 않게)."""
    ui = _ui()
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert ui.SCROLL_TOP in _html(at)  # 처음 열 때
    at.run(timeout=30)
    assert ui.SCROLL_TOP not in _html(at)
    at.button(key="landing_start_end").click().run(timeout=30)  # 소개 → 묻기
    assert ui.SCROLL_TOP in _html(at) and 'data-testid="stMain"' in _html(at)
    first = _html(at)
    at.sidebar.toggle(key="synthetic").set_value(True).run(timeout=30)  # 같은 단계
    assert ui.SCROLL_TOP not in _html(at)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)  # 묻기 → 계획 확인
    assert ui.SCROLL_TOP in _html(at)
    assert _html(at) != first  # 같은 자리에 같은 글이면 브라우저가 다시 돌리지 않으므로 번호가 달라야 함
    at.button(key="to_landing").click().run(timeout=30)  # → 소개
    assert ui.SCROLL_TOP in _html(at)
    at.button(key="landing_start").click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)  # → 결과
    assert at.session_state.step == "result" and ui.SCROLL_TOP in _html(at)
    at.run(timeout=30)
    assert ui.SCROLL_TOP not in _html(at)


def _fake_asks(monkeypatch, questions: list[str]):
    """AI 대신 되묻기만 하는 가짜 (API 호출·비용 없음)."""
    from types import SimpleNamespace as NS

    def ask(q, i):
        tool = NS(
            type="tool_use", id=f"tu_ask_{i}", name="ask_user", input={"question": q, "options": ["예"]}
        )
        return NS(content=[tool], stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))

    class Fake:
        def __init__(self):
            self.messages, self.replies = self, [ask(q, i) for i, q in enumerate(questions)]

        def create(self, **_):
            return self.replies.pop(0)

    fake = Fake()
    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: fake)


def test_AI_되묻기가_새로_뜨면_그_상자가_보이게_스크롤한다(monkeypatch):
    """되묻기(질문과 선택지)가 «계획 세우기» 단추 아래 화면 밖에 생겨 사용자가 못 봤음 (2026-11-16)."""
    ui = _ui()
    _fake_asks(monkeypatch, ["어느 곳인가요?", "언제인가요?"])
    at = _enter()
    assert ui.SCROLL_TO not in _html(at)
    _ask_ai(at, "축제 효과 보여줘")
    assert any("어느 곳인가요?" in i.value for i in at.info)
    assert ui.SCROLL_TO in _html(at) and "st-key-or_ask_box" in _html(at)

    def token() -> str:  # 브라우저가 «이 되묻기에는 이미 스크롤했다»를 가리는 표시
        return re.search(r"var t=(\"[^;]*\");", _html(at)).group(1)

    first = token()
    at.sidebar.toggle(key="allow_network").set_value(True).run(timeout=30)  # 다시 그릴 뿐: 되묻기는 그대로
    # 실제 화면에서는 새로 뜬 실행 바로 뒤에 다시 그리기가 이어져 스크립트가 돌기 전에 사라졌음 (2026-11-17).
    # 그래서 상자가 보이는 동안은 실행마다 내고, 같은 되묻기면 같은 표시라 브라우저가 한 번만 돌림
    assert any("어느 곳인가요?" in i.value for i in at.info) and token() == first
    next(b for b in at.button if b.label == "예").click().run(timeout=30)  # 답하면 다음 되묻기
    assert any("언제인가요?" in i.value for i in at.info) and token() != first
    assert "behavior:'smooth'" not in _html(at)  # 부드럽게 내리면 다시 그리는 동안 끊김


def test_화면에_넣는_스크립트에는_꺾쇠가_없다(monkeypatch):
    """Streamlit은 st.html의 스크립트 글에 «<» 뒤 글자·숫자가 있으면 스크립트를 통째로 지웁니다.
    «n++<30»이 든 되묻기 스크롤이 실제 화면에서 한 번도 돌지 않았음 (2026-11-17). 글이 나갔는지만 보는
    시험으로는 못 잡아서, 나간 스크립트 글 자체를 봅니다."""
    ui = _ui()
    with pytest.raises(ValueError):
        ui._script("if(n<3){}")
    _fake_asks(monkeypatch, ["3<5 인가요? <b>굵게</b>"])  # AI가 쓴 글에 «<»가 있어도
    at = _enter()
    _ask_ai(at, "축제 효과 보여줘")
    scripts = re.findall(r"<script>(.*?)</script>", _html(at), flags=re.S)
    assert any(ui.SCROLL_TO in s for s in scripts) and all("<" not in s for s in scripts)


def test_전에_만든_보고서_알림은_한_줄로_뜨고_자세히를_눌러야_펼쳐진다(tmp_path, monkeypatch):
    """오른쪽 아래 알림창이 1024~1366px 창에서 질문 칸 오른쪽 절반과 «종료일» 칸을 덮었음 (2026-11-16).
    처음에는 한 줄(건수 + «자세히»)만, 누르면 전체 상자가 펼쳐지고 «접기»로 다시 줄임."""
    old = _old_run(monkeypatch, tmp_path)
    at = _enter()
    assert msg.OLD_RUNS_MINI.format(n=1) in _old_notice(at)
    assert not at.warning and not [c for c in at.checkbox if c.key == "old_runs_ok"]
    assert [b.key for b in at.main.button if (b.key or "").startswith("old_runs")] == ["old_runs_more"]
    at.button(key="old_runs_more").click().run(timeout=30)
    assert msg.OLD_RUNS_TITLE in _old_notice(at) and len(at.warning) == 1
    assert at.button(key="old_runs_go").disabled  # 확인 칸을 체크해야 켜짐 (그대로)
    at.button(key="old_runs_less").click().run(timeout=30)
    assert msg.OLD_RUNS_MINI.format(n=1) in _old_notice(at) and not at.warning
    at.button(key="old_runs_more").click().run(timeout=30)
    at.button(key="old_runs_keep").click().run(timeout=30)  # «그대로 두기»로 닫힘 (그대로)
    assert old.exists() and not _old_notice(at)


def test_사이드바_맨_위_날짜_범위는_줄_가운데서_갈리지_않는다():
    """«내장 데이터 기간: 2023-07-01 ~ 2026-08-» / «31»로 갈렸음 (2026-11-16). 범위를 한 덩어리로."""
    import re

    at = _enter()
    (status,) = [c.value for c in at.sidebar.caption if msg.DATA_PERIOD.split(":")[0] in c.value]
    assert re.search(r'<span class="or-nowrap">\d{4}-\d\d-\d\d ~ \d{4}-\d\d-\d\d</span>', status)
    assert status.endswith(msg.AI_NO_KEY[-12:]) and status.count("\n") == 1  # 둘째 줄(AI 상태)은 그대로


def test_소개_화면의_받아_가요_카드_넷은_고르게_놓인다():
    """폭에 따라 3장 + 1장으로 나뉘었음 (2026-11-16). 넷은 4열 또는 2×2로만."""
    ui = _ui()
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    page = "".join(m.value for m in at.main.markdown)
    four = page.split('class="or-land-grid or-land-four"')
    assert len(four) == 2 and four[1].split("</div></div>")[0].count('class="or-land-item"') == 4
    assert page.count('class="or-land-grid"') == 2  # 세 칸짜리 둘은 그대로
    assert ".or-land-four {grid-template-columns: repeat(4, minmax(0, 1fr));}" in ui.CSS
    assert ".or-land-four {grid-template-columns: repeat(2, minmax(0, 1fr));}" in ui.CSS


def _theme() -> dict:
    import tomllib

    path = MAIN.parents[1] / ".streamlit" / "config.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))["theme"]


def test_화면_글자_굵기는_들어_있는_글꼴의_굵기만_쓴다():
    """Pretendard는 400·600만 들어 있는데 CSS가 700·800을 썼음 (2026-11-16). 보이는 굵기는 600으로 같음."""
    import re

    have = {str(f["weight"]) for f in _theme()["fontFaces"]}
    src = "".join(p.read_text(encoding="utf-8") for p in MAIN.parent.rglob("*.py"))
    used = set(re.findall(r"font-weight:\s*(\d+)", src))
    assert used and used <= have, used - have


def test_불러오는_화면의_바탕색은_앱_바탕색과_같다():
    """불러오는 화면은 흰색, 앱은 미색이라 넘어갈 때 색이 바뀌었음 (2026-11-16)."""
    root, bg = MAIN.parents[1], _theme()["backgroundColor"]
    html = (root / "packaging" / "loading.html").read_text(encoding="utf-8")
    css = (root / "packaging" / "first_load.css").read_text(encoding="utf-8")
    assert f"background: {bg};" in html.split("</style>")[0]
    assert f"background: {bg};" in css


def test_안내_상자는_기본_파란색이_아니라_화면의_초록_계열이다():
    """«가상 데이터로 미리 보는 중»과 AI 되묻기 질문 상자가 Streamlit 기본 파란색이었음 (2026-11-16)."""
    ui = _ui()
    assert '.st-key-or_note [data-testid="stAlertContainer"]' in ui.CSS
    assert '.st-key-or_ask_box [data-testid="stAlertContainer"]' in ui.CSS
    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True).run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert [i.value for i in at.info] == [msg.SYNTHETIC_ON]


@pytest.mark.parametrize("step", ["ask", "review", "result"])
def test_본문_맨_아래에_원본_데이터_문장과_버전이_늘_보인다(step):
    """예전에는 모든 화면 아래에 있던 문장과 버전이 새 디자인에서 사라졌음 (2026-11-16)."""
    from oreum import __version__
    from oreum.rules import default_rules

    at = _enter()
    at.sidebar.toggle(key="synthetic").set_value(True).run(timeout=30)
    if step != "ask":
        next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    if step == "result":
        next(b for b in at.button if b.label == msg.REVIEW_GO_RUN).click().run(timeout=120)
    assert at.session_state.step == step
    rules = default_rules()
    foot = at.main.caption[-1].value
    assert msg.FOOTER_DATA_STAYS in foot
    assert msg.ABOUT_VERSION.format(app=__version__, rules=rules.version, hash=rules.hash) in foot


def test_받기_화면_맨_아래에도_원본_데이터_문장이_보인다():
    at = _center_plan_checked(_start())
    assert at.session_state.step == "get" and msg.FOOTER_DATA_STAYS in at.main.caption[-1].value


def test_소개_화면_바닥글은_그대로이고_본문_바닥글은_없다():
    at = AppTest.from_file(str(MAIN)).run(timeout=30)
    assert not any(msg.FOOTER_DATA_STAYS in c.value for c in at.caption)
    assert all(line in "".join(m.value for m in at.main.markdown) for line in msg.LANDING_FOOTER)


def test_단계_표시줄_바로_아래의_단추와_제목은_간격을_둔다():
    """«← 계획 확인으로» 단추와 «계획 확인» 제목이 단계 표시줄에 바짝 붙었음 (2026-11-16)."""
    rule = '[data-testid="stElementContainer"]:has(.or-steps) + [data-testid="stElementContainer"]'
    assert rule + " {margin-top: 2rem;}" in _ui().CSS


# ---------------------------------------------------------------- 패키지 2.9 시험에서 나온 것 (2026-11-17)


def test_추천을_누르면_비_확인_칸도_사례의_기본값으로_돌아온다():
    """비 확인을 끈 채 «방어축제»를 누르면 꺼진 채로 분석되어, 소개 화면의 예시(근거 강함)와 달리
    «근거 약함»이 나왔음 (2026-11-17 사용자 제보: 강수 자료 없이 판정하면 «약함»까지)."""
    at = _start()
    at.button(key="ex_방어축제").click().run(timeout=30)
    at.checkbox(key="f_rain").uncheck().run(timeout=30)
    at.button(key="ex_방어축제").click().run(timeout=30)
    assert at.checkbox(key="f_rain").value is True
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    assert at.session_state.draft.rain.use is True


def test_추천_사례는_이름이_겹쳐_보이지_않는다():
    """«방어축제»와 «방어축제 2025»가 나란히 있어 같은 것으로 보였음 (2026-11-17 사용자)."""
    for names in (list(msg.ASK_EXAMPLES), list(msg.FORM_EXAMPLES)):
        assert not [(a, b) for a in names for b in names if a != b and b.startswith(a)], names


def test_키_없이_계획을_고치다_키를_넣으면_AI로_묻는_화면이_된다(monkeypatch):
    """폼 모드가 «새 질문»까지 남아, 키를 넣어도 입력 폼이 그대로였음 (2026-11-17 사용자 제보)."""
    at = _start()
    at.button(key="ex_방어축제").click().run(timeout=30)
    next(b for b in at.button if b.label == msg.FORM_SUBMIT).click().run(timeout=30)
    next(b for b in at.button if b.label == msg.REVIEW_AGAIN).click().run(timeout=30)
    assert at.session_state.form_mode and any(h.value == msg.FORM_TITLE for h in at.subheader)
    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: object())
    at.run(timeout=30)
    assert not at.exception
    assert any(b.label == msg.ASK_BUTTON for b in at.button)
    assert not any(h.value == msg.FORM_TITLE for h in at.subheader)


def test_AI가_켜진_채_폼에_와_있으면_AI로_돌아가는_단추가_있다(monkeypatch):
    """AI 서버가 한 번 오류를 내면 폼으로 넘어가고, AI로 돌아가려면 «새 질문»으로 다시 적어야 했음."""

    class Broken:
        def __init__(self):
            self.messages = self

        def create(self, **_):
            raise RuntimeError("overloaded")

    monkeypatch.setattr("oreum.llm.make_client", lambda *_a, **_k: Broken())
    at = _app().run(timeout=30)
    at.text_area(key="question").set_value("성산읍 방문인구 2026년 상반기 추이")
    next(b for b in at.button if b.label == msg.ASK_BUTTON).click().run(timeout=30)
    assert any(msg.PLAN_FAIL["LLM_ERROR"] in w.value for w in at.warning)
    assert any(h.value == msg.FORM_TITLE for h in at.subheader)
    at.button(key="back_to_ai").click().run(timeout=30)
    assert any(b.label == msg.ASK_BUTTON for b in at.button)
    assert not at.warning and at.text_area(key="question").value.startswith("성산읍")


def test_암호와_키_칸은_브라우저의_비밀번호_제안을_끄고_암호_정하기는_한_양식이다():
    """암호·키 칸에서 브라우저가 «안전한 비밀번호 만들기»를 권했고, «암호 정하기»는 둘째 칸에 치고 바로
    누르면 같은 암호도 다르다고 나올 때가 있었음 (2026-11-17 사용자 제보). 소스로 확인."""
    src = MAIN.read_text(encoding="utf-8")
    boxes = re.findall(
        r"st\.text_input\((?:[^()]|\([^()]*\))*?type=\"password\"(?:[^()]|\([^()]*\))*?\)", src, re.S
    )
    assert len(boxes) >= 6 and all("autocomplete=PW_AUTO" in b for b in boxes), boxes
    at = _start()
    assert at.sidebar.text_input(key="lock_new").form_id and at.sidebar.text_input(key="lock_again").form_id
    # «암호 바꾸기»의 새 암호 칸도 같은 꼴 (암호를 정한 뒤 «암호 바꾸기»를 펼쳐야 나오는 칸이라 소스로 확인)
    assert src.count("st.form(") >= 3 and 'st.form("lock_change_form"' in src
    assert "st.form_submit_button(msg.LOCK_CHANGE_GO" in src


def test_만든_보고서_목록은_다섯_건까지_한_건씩_상자에_담아_보인다(tmp_path, monkeypatch):
    """2026-11-18 사용자: 목록이 길어지면 지저분하고, 한 건이 세로로 길고, 어디까지가 한 건인지 안 보였음."""
    import shutil

    from app import main as app_main

    old = _old_run(monkeypatch, tmp_path)
    names = [old.name]
    for i in range(app_main.PAST_RUNS_SHOWN + 1):  # 모두 7건
        shutil.copytree(old, old.with_name(f"more{i}"))
        names.append(f"more{i}")
    at = _app()
    at.session_state["my_runs"] = names
    at.run(timeout=30)
    (box,) = [e for e in at.sidebar.expander if e.label == msg.PAST_RUNS.format(n=app_main.PAST_RUNS_SHOWN)]
    assert [b.label for b in box.button] == [msg.PAST_PLAN] * app_main.PAST_RUNS_SHOWN
    items = [m.value for m in box.markdown if 'class="or-past"' in m.value]
    assert len(items) == app_main.PAST_RUNS_SHOWN  # 한 건의 글은 한 덩어리 (판정·때·대상·코드)
    assert all('class="or-code"' in v for v in items)
    assert msg.PAST_RUNS_MORE.format(n=app_main.PAST_RUNS_SHOWN) in [c.value for c in box.caption]
    # 다섯 건 이하면 안내가 없음
    few = _app()
    few.session_state["my_runs"] = names[:2]
    few.run(timeout=30)
    (box,) = [e for e in few.sidebar.expander if e.label == msg.PAST_RUNS.format(n=2)]
    assert not box.caption


def test_올린_파일_모두_지우기는_올리기_칸을_새로_그리게_한다():
    """올린 CSV가 많을 때 하나씩 ×를 누르지 않게 (2026-11-18 사용자). 파일은 브라우저 칸이 들고 있어
    칸의 키를 바꿔 빈 칸으로 새로 그림. 읽은 결과는 칸이 빈 것을 보고 지움 (하나씩 다 지웠을 때와 같은 길)."""
    import inspect

    from app.views import result

    src = inspect.getsource(result._center_box)
    assert "center_upload_{ss.get('upload_gen', 0)}" in src and "on_click=_clear_uploaded" in src
    at = _app().run(timeout=30)
    assert "upload_gen" not in at.session_state
    result.ss["upload_gen"] = 3
    try:
        result._clear_uploaded()
        assert result.ss["upload_gen"] == 4
    finally:
        del result.ss["upload_gen"]
