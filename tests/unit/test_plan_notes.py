"""«AI가 정한 것» 안내 (oreum/plan/notes.py). 질문과 계획을 견줘 AI가 묻지 않고 정한 것을 찾습니다."""

from __future__ import annotations

import pytest

from oreum.plan.form import draft_from_form
from oreum.plan.notes import _josa, plan_notes


def _draft(kind="status", ds="hub:583", metric="pop_visit", targets=(("애월읍", "2025-11-01", "2026-10-31"),),
           filters=(), period="D", question="질문"):  # fmt: skip
    form = {
        "kind": kind, "metric_id": metric, "dataset_ids": [ds], "period": period,
        "targets": [{"emd_nm": n, "start": s, "end": e} for n, s, e in targets],
        "period_range": None, "direction": "two", "commercial": False, "rain_use": False,
        "filters": [{"column": c, "contains": w} for c, w in filters],
    }  # fmt: skip
    return draft_from_form(form, question)


def _texts(draft, said, level=None):
    return [n.text for n in plan_notes(draft, said) if level is None or n.level == level]


# ---------------------------------------------------------------- 기간 기본값


def test_기간_없는_현황은_잡은_기간을_알린다():
    got = _texts(
        _draft(targets=(("대륜동", "2025-11-01", "2026-10-31"),)), "대륜동 방문객 요즘 어때요", "warn"
    )
    assert len(got) == 1 and "기간을 말씀하지 않으셔서 이렇게 잡았어요: 2025-11-01 ~ 2026-10-31." in got[0]


def test_코드가_자료가_있는_최근_기간으로_당겼으면_그렇게_알린다():
    """기간을 말하지 않은 현황 계획이 자료 끝을 넘어 코드가 당긴 경우 (oreum.plan.loop, 2026-11-16)."""
    from datetime import date

    d = _draft(targets=(("대륜동", "2025-09-01", "2026-08-31"),))
    moved = (date(2025, 9, 1), date(2026, 8, 31))
    got = [n.text for n in plan_notes(d, "대륜동 방문객 요즘 어때요", moved=moved) if n.level == "warn"]
    want = "기간을 말씀하지 않아 자료가 있는 최근 12개월(2025-09-01 ~ 2026-08-31)로 봤어요."
    assert len(got) == 1 and got[0].startswith(want)
    # 확인 화면에서 기간을 바꿨으면(당긴 기간과 다르면) 전처럼 «이렇게 잡았어요»
    other = _draft(targets=(("대륜동", "2025-01-01", "2025-06-30"),))
    got = [n.text for n in plan_notes(other, "대륜동 방문객 요즘 어때요", moved=moved)]
    assert any("이렇게 잡았어요: 2025-01-01 ~ 2025-06-30." in t for t in got)
    # 달로 떨어지지 않는 기간은 날 수로
    days = (date(2026, 8, 1), date(2026, 8, 20))
    d = _draft(targets=(("대륜동", "2026-08-01", "2026-08-20"),))
    got = [n.text for n in plan_notes(d, "대륜동 방문객 요즘 어때요", moved=days)]
    assert any("자료가 있는 최근 20일(2026-08-01 ~ 2026-08-20)로 봤어요." in t for t in got)


def test_되묻기에서_주제가_바뀐_계획은_처음_질문과_다른_것을_분석한다고_알린다():
    from oreum.plan.notes import changed_question, split_changed, stale_words

    first, answer = "들불축제 때 사람 얼마나 왔어요", "2025년 방어축제(대정읍) 때 방문객 보기"
    q = changed_question(first, answer)
    assert split_changed(q) == (first, answer) and split_changed(first) == (first, None)
    assert stale_words(q) == ["들불축제"] and stale_words(first) == []
    assert stale_words(changed_question("애월읍 축제 효과", "대정읍으로")) == ["애월읍"]

    targets = (("대정읍", "2025-11-20", "2025-11-23"),)
    d = _draft(kind="single", targets=targets, question=q)
    said = f"{first} {answer}"
    got = [n.text for n in plan_notes(d, said, "어느 축제인가요?") if n.level == "warn"]
    assert "처음 질문과 다른 것을 분석해요: 대정읍, 2025-11-20 ~ 2025-11-23. 맞는지 확인해 주세요." in got
    same = _draft(kind="single", targets=targets, question=first)
    assert not any("처음 질문과 다른" in n.text for n in plan_notes(same, said))


def test_바뀐_질문_글에는_주제를_말한_답_하나만_붙인다():
    """되묻기 답을 모두 붙여 보고서 제목이 «… (되묻기에서 바꿈: 2025년이요 / 잘 모르겠어요 / …)»였음."""
    from oreum.plan.notes import topic_answer

    answers = ["2025년이요", "잘 모르겠어요", "그럼 2025년 방어축제(대정읍) 때 방문객으로 바꿔서 봐 주세요",
               "2025.11.20~2025.11.23 (행사표에 있는 날짜)"]  # fmt: skip
    assert topic_answer(answers) == answers[2]
    assert topic_answer(["2025년이요", "네"]) == "2025년이요 / 네"  # 주제를 말한 답이 없으면 모두


@pytest.mark.parametrize(
    "said",
    ["애월읍 방문객 2024년 추이", "애월읍 방문객 작년 하반기", "애월 방문객 최근 6개월",
     "애월 24년 7월 방문객", "애월 방문객 3/1부터 어때", "애월 여름 방문객", "애월 추석 연휴 방문객"],
)  # fmt: skip
def test_기간을_말했으면_기간_안내는_없다(said):
    assert not any("기간을 말씀하지" in t for t in _texts(_draft(), said))


def test_돌봄은_봄으로_읽지_않는다():
    got = _texts(_draft(), "애월읍 돌봄센터 근처 방문객 어때")
    assert any("기간을 말씀하지" in t for t in got)
    assert not any("«봄»" in t for t in got)


def test_효과_분석에는_기간_기본값_안내를_띄우지_않는다():
    d = _draft(kind="single", targets=(("대정읍", "2024-11-28", "2024-12-01"),))
    assert not any("기간을 말씀하지" in t for t in _texts(d, "방어축제 방문객 효과"))


# ---------------------------------------------------------------- 업종 빠짐


def test_허브_데이터로_업종을_물으면_전체를_본다고_알린다():
    got = _texts(_draft(), "애월 카페 손님 요즘 어때", "warn")
    assert any("업종으로 나눌 수 없어서, «카페»만이 아니라 애월읍 전체의 방문인구를 봅니다" in t for t in got)


def test_센터_데이터에서_좁히기를_뺐으면_넣을_수_있다고_알린다():
    d = _draft(
        ds="center:1-19", metric="pos_amt", period="M", targets=(("애월읍", "2026-01-01", "2026-06-30"),)
    )
    got = _texts(d, "애월읍 한식 매출 2026년 상반기", "warn")
    assert got == ["«한식»으로 좁히지 않아서 애월읍 전체 업종의 총매출액을 봅니다. "
                   "«업종 등 일부만 보기»에서 넣을 수 있어요."]  # fmt: skip


def test_좁혔으면_업종_안내가_없다_여러_업종이면_빠진_것만():
    d = _draft(ds="center:1-19", metric="pos_amt", period="M",
               targets=(("애월읍", "2026-01-01", "2026-06-30"),),
               filters=(("biz_mid_nm", "한식"),))  # fmt: skip
    assert _texts(d, "애월읍 한식 매출 2026년 상반기") == []
    got = _texts(d, "애월읍 한식·카페 매출 2026년 상반기", "warn")
    assert got == [
        "«카페»로 따로 좁히지 않았어요. 지금은 애월읍의 «한식»만 봅니다. "
        "«업종 등 일부만 보기»에서 바꿀 수 있어요."
    ]


@pytest.mark.parametrize("said", ["애월 카페거리 방문객 2024년", "한림 카페 골목 방문객 2024년"])
def test_장소_이름_속_업종은_업종으로_보지_않는다(said):
    assert not any("업종" in t for t in _texts(_draft(), said))


def test_카페로_좁혀_달라는_말은_업종으로_본다():
    assert any("«카페»" in t for t in _texts(_draft(), "애월 2024년 방문객 카페로 좁혀서"))


# ---------------------------------------------------------------- «부터», «효과»만


def test_부터만_있으면_그_달_말일까지로_잡았다고_알린다():
    d = _draft(kind="single", targets=(("구좌읍", "2024-04-01", "2024-04-30"),))
    got = _texts(d, "구좌읍 셔틀버스 2024년 4/1부터 운행 효과 방문객", "warn")
    assert len(got) == 1 and "사건 기간을 이렇게 잡았어요: 2024-04-01 ~ 2024-04-30." in got[0]


@pytest.mark.parametrize(
    ("said", "end"),
    [("구좌읍 셔틀버스 2024.4.1부터 6.30까지 방문객", "2024-06-30"),  # 끝을 말함
     ("구좌읍 셔틀버스 2024.4.1~ 방문객", "2024-04-30"),  # «~»로 범위를 씀
     ("구좌읍 셔틀버스 2024.4.1부터 방문객 6월 30일까지 했어요", "2024-06-30")],  # 되묻기에 끝을 답함
)  # fmt: skip
def test_끝을_말했으면_부터_안내가_없다(said, end):
    d = _draft(kind="single", targets=(("구좌읍", "2024-04-01", end),))
    assert not any("끝나는 날" in t for t in _texts(d, said))


def test_효과만_물으면_방문인구로_정했다고_알린다():
    d = _draft(kind="single", targets=(("대정읍", "2024-11-28", "2024-12-01"),))
    assert any(
        "방문인구(다녀간 사람 수)로 봅니다" in t for t in _texts(d, "2024.11.28~12.1 대정읍 방어축제 효과")
    )
    assert _texts(d, "2024.11.28~12.1 대정읍 방어축제 뒤 방문객") == []


def test_문_연_뒤로처럼_끝이_열린_말도_끝날을_정했다고_알린다():
    """실제 AI 기록 S-16: «9월2일 물류센터 문열었는데 그 뒤로» → AI가 끝날을 9/30 또는 12/31로 정함."""
    d = _draft(kind="single", metric="pop_worker", targets=(("영천동", "2024-09-02", "2024-12-31"),))
    got = _texts(d, "영천동에 24년 9월2일 물류센터 문열었는데 그 뒤로 근무인구 달라졌나?", "warn")
    assert got and "이렇게 잡았어요: 2024-09-02 ~ 2024-12-31." in got[0]


@pytest.mark.parametrize("said", ["우도 땅콩축제 10/17~19 외국인 방문객 늘었어요?",
                                  "연동에 중국 단체관광객 많이 온다던데 24년 추이"])  # fmt: skip
def test_외국인을_물었는데_내국인_데이터면_알린다(said):
    """실제 AI 기록 H-09·H-17·S-13: 외국인 질문을 내국인 유동인구로 세움."""
    assert "이 데이터는 내국인만 셉니다. 외국인 방문객은 들어 있지 않아요." in _texts(_draft(), said, "warn")


def test_외국인_말이_없으면_내국인_안내도_없다():
    assert not any("내국인" in t for t in _texts(_draft(), "애월 방문객 2024년 추이"))


def test_행사_이름_속_업종과_같은_업종_말은_빠진_것으로_보지_않는다():
    """실제 AI 기록 H-02: «커피축제 … 카페 매출»을 «카페»로 좁혔는데 «커피»가 빠졌다고 떴음."""
    d = _draft(kind="single", ds="center:1-19", metric="pos_amt", period="M",
               targets=(("노형동", "2025-10-10", "2025-10-12"),),
               filters=(("biz_mid_nm", "카페"),))  # fmt: skip
    assert _texts(d, "작년에 노형서 10월10일부터 12일까지 커피축제 했는데 카페 매출 올랐는지") == []
    assert _texts(d, "노형동 커피 매출 2025년 10월 10~12일") == []  # «커피»는 «카페»와 같은 업종


def test_달을_말했으면_계절_안내가_없다():
    """실제 AI 기록 H-08: «24년 12월 한달 … 겨울관광»에 «겨울은 12~2월»이 떠서 틀린 안내였음."""
    d = _draft(kind="status", targets=(("애월읍", "2024-12-01", "2024-12-31"),))
    assert not any("«겨울»" in t for t in _texts(d, "24년 12월 한달 겨울관광 애월 방문객"))
    assert not any("«여름»" in t for t in _texts(d, "24년 여름(7~8월) 애월 방문객"))


# ---------------------------------------------------------------- AI가 말한 것과 다르게 세움 (실제 AI 기록)


def test_말한_달과_계획_날짜가_다르면_알린다():
    """실제 AI 기록 D-14: «중앙동 2024년 9월 한 달»이라 답했는데 4월로 세움."""
    d = _draft(kind="single", targets=(("중앙동", "2024-04-01", "2024-04-30"),))
    got = _texts(d, "서귀포 축제 뒤에 사람 늘었나 중앙동 2024년 9월 한 달", "warn")
    assert any("말씀하신 날짜(2024년, 9월)가 계획 날짜와 달라요" in t for t in got)
    ok = _draft(kind="single", targets=(("중앙동", "2024-09-01", "2024-09-30"),))
    assert not any(
        "계획 날짜와 달라요" in t for t in _texts(ok, "서귀포 축제 뒤에 사람 늘었나 중앙동 2024년 9월 한 달")
    )


@pytest.mark.parametrize(
    ("said", "targets"),
    [("노형 근무인구 23년12월부터 24년3월까지", (("노형동", "2023-12-01", "2024-03-31"),)),
     ("중문 24년 7/20~21 버스킹 방문객", (("중문동", "2024-07-20", "2024-07-21"),)),
     ("애월 방문객 3개월 동안 2024년 5월부터 7월까지", (("애월읍", "2024-05-01", "2024-07-31"),)),
     ("예산 3억 들인 행사 중문동 2024년 10월 15일부터 17일까지", (("중문동", "2024-10-15", "2024-10-17"),))],
)  # fmt: skip
def test_말한_날짜가_계획에_있으면_불일치_안내가_없다(said, targets):
    assert not any("계획 날짜와 달라요" in t for t in _texts(_draft(kind="single", targets=targets), said))


def test_말하지_않은_지역과_행사_날짜를_AI가_정하면_알린다():
    """실제 AI 기록 D-17: «몰라 그냥 아무거나»에 대정읍 방어축제 계획을 지어냄."""
    d = _draft(kind="single", targets=(("대정읍", "2024-11-28", "2024-12-01"),))
    got = _texts(d, "행사 효과 알려줘 몰라 그냥 아무거나", "warn")
    assert "대정읍은 질문에 없던 지역이에요. AI가 정했으니 맞는지 확인해 주세요." in got
    assert any("행사 날짜(2024-11-28 ~ 2024-12-01)는 말씀하신 것이 아니라 AI가 정했어요" in t for t in got)


@pytest.mark.parametrize(
    ("said", "name"),
    [("애월 방문객 2024년", "애월읍"), ("이도2동 2024년 방문객", "이도2동"), ("용담2동 매출 추이", "용담2동"),
     ("연동 2024년 거주인구", "연동"), ("서귀포 정방·중앙·천지동 2024년", "천지동")],
)  # fmt: skip
def test_줄인_지역_이름도_말한_것으로_본다(said, name):
    d = _draft(targets=((name, "2024-01-01", "2024-12-31"),))
    assert not any("질문에 없던 지역" in t for t in _texts(d, said))


def test_달_전체_사업이나_날을_말한_행사는_날짜_추측_안내가_없다():
    month = _draft(kind="single", targets=(("일도1동", "2024-10-01", "2024-10-31"),))
    assert not any(
        "AI가 정했어요" in t for t in _texts(month, "일도1동에서 24년 10월 한달동안 팝업 사업 방문객")
    )
    week = _draft(
        kind="multi", targets=(("서홍동", "2025-10-06", "2025-10-12"), ("동홍동", "2025-10-06", "2025-10-12"))
    )
    got = _texts(week, "작년 10월 둘째 주에 서홍동 동홍동 올레 축제 방문객")  # 실제 AI 기록 S-11
    assert not any("AI가 정했어요" in t or "그 주가 아니에요" in t for t in got)
    assert any(t.startswith("«10월 둘째 주»를 이렇게 봤어요: 2025-10-06 ~ 2025-10-12.") for t in got)


def test_부터_뒤에_끝날을_말했으면_끝날_안내가_없다():
    """실제 AI 기록 D-13·D-15: «11월 28일부터 12월 1일», «7월 20일부터 21일»은 끝날을 말한 것."""
    d = _draft(kind="single", targets=(("대정읍", "2024-11-28", "2024-12-01"),))
    assert not any(
        "끝나는 날" in t for t in _texts(d, "방어축제 대정읍 2024년 11월 28일부터 12월 1일 방문객")
    )
    d = _draft(kind="single", targets=(("성산읍", "2024-07-20", "2024-07-21"),))
    assert not any(
        "끝나는 날" in t for t in _texts(d, "아 아니다 성산읍이었어, 2024년 7월 20일부터 21일 방문객")
    )


def test_차례로_시작한_사업은_지역마다_기간을_보인다():
    """골든 P-11: 첫 지역(구좌읍) 날짜만 보였음."""
    d = _draft(
        kind="staggered",
        targets=(("구좌읍", "2024-03-01", "2024-03-31"), ("성산읍", "2024-04-01", "2024-04-30")),
    )
    got = _texts(d, "동부권 셔틀버스를 구좌 3/1, 성산 4/1(2024)부터 방문객", "warn")
    assert any("구좌읍 2024-03-01 ~ 2024-03-31, 성산읍 2024-04-01 ~ 2024-04-30" in t for t in got)


def test_야시장은_장소로_보지_않는다():
    d = _draft(kind="single", targets=(("한림읍", "2024-06-01", "2024-06-30"),))
    assert not any("«시장»" in t for t in _texts(d, "2024.6.1~30 한림읍 야시장 운영 효과"))
    assert any("«시장»" in t for t in _texts(d, "2024.6.1~30 한림읍 매일시장 행사 효과"))


# ---------------------------------------------------------------- 회색 안내


def test_계절_장소_매출_사람은_회색으로_알린다():
    d = _draft(targets=(("표선면", "2024-07-01", "2024-08-31"),))
    info = _texts(d, "2024년 여름 표선 해수욕장 사람 많았나", "info")
    assert "«여름»은 7~8월로 봅니다." in info
    assert any("«해수욕장»만 따로 볼 수는 없어서 표선면 전체로" in t for t in info)
    assert any("방문인구(다녀간 사람)로 봅니다" in t for t in info)
    card = _draft(
        ds="center:1-08", metric="card_amt", period="M", targets=(("애월읍", "2026-01-01", "2026-06-30"),)
    )
    assert any("카드 매출로 봅니다" in t for t in _texts(card, "애월 매출 2026년 상반기", "info"))
    assert not any("카드 매출" in t for t in _texts(card, "애월 카드 매출 2026년 상반기"))


def test_효과_분석의_계절은_계절_안내를_띄우지_않는다():
    """효과 분석의 «여름 축제»는 AI가 날짜를 묻는 규칙이라 계절 범위를 쓰지 않음."""
    d = _draft(kind="single", targets=(("표선면", "2024-07-26", "2024-07-28"),))
    assert not any("«여름»" in t for t in _texts(d, "2024년 여름 표선 축제 7.26~28 방문객"))


def test_노란_안내가_회색보다_앞에_온다():
    levels = [n.level for n in plan_notes(_draft(), "애월 카페 해변 사람 요즘")]
    assert levels == sorted(levels, key=lambda x: x != "warn") and "warn" in levels and "info" in levels


@pytest.mark.parametrize(
    ("word", "pair", "want"),
    [("방문인구", "을를", "방문인구를"), ("총매출액", "을를", "총매출액을"), ("«한식»", "으로", "«한식»으로"),
     ("«카페»", "으로", "«카페»로"), ("«물»", "으로", "«물»로"), ("«봄»", "은는", "«봄»은"),
     ("«여름»", "은는", "«여름»은"), ("«가을»", "은는", "«가을»은"), ("«겨울»", "은는", "«겨울»은")],
)  # fmt: skip
def test_받침에_맞는_조사(word, pair, want):
    assert _josa(word, pair) == want


# ---------------------------------------------------------------- 끝말로 찾는 업종·장소 (한계 보완)


@pytest.mark.parametrize(
    ("said", "word"),
    [("화북동 국밥집 매출 2024년", "«국밥집»"), ("일도1동 옷가게들 2024년 손님", "«옷가게»"),
     ("노형 정육점 매출 2024년", "«정육점»"), ("연동 중국집 사장님들 2024년 매출", "«중국집»"),
     ("애월 떡집이 2024년에 장사 잘됐나", "«떡집»"), ("한림 꽃집 2024년 매출", "«꽃집»"),
     ("삼도2동 고기식당 2024년 매출", "«고기식당»"), ("함덕 해장국전문점 2024년 매출", "«해장국전문점»")],
)  # fmt: skip
def test_목록에_없는_업종도_끝말로_찾는다(said, word):
    assert any(word in t for t in _texts(_draft(), said, "warn"))


@pytest.mark.parametrize(
    "said",
    ["애월 상인회 회원 모집 효과 2024년 방문객", "우리 가게 매출 2024년 애월", "동네 식당 매출 2024년 애월",
     "애월 맛집 2024년 방문객", "애월 한식당 매출 2024년", "애월 일식집 2024년 매출",
     "애월 2024년 사진 편집 행사 방문객", "애월 식당 매출 2024년", "애월 가게 매출 2024년",
     "애월 2024년 집중 홍보 방문객", "애월 2024년 집회 방문객"],
)  # fmt: skip
def test_업종이_아닌_집_가게_식당은_업종으로_보지_않는다(said):
    """«모집·편집·집중», «우리 가게·동네 식당·맛집»은 업종이 아님. «한식당»은 목록의 «한식»으로 한 번만."""
    got = [t for t in _texts(_draft(), said) if "업종으로 나눌 수 없어서" in t]
    assert all("«한식»" in t or "«일식»" in t for t in got), got


def test_끝말_업종을_좁혔으면_빠진_것으로_보지_않는다():
    d = _draft(ds="center:1-19", metric="pos_amt", period="M",
               targets=(("화북동", "2024-01-01", "2024-06-30"),),
               filters=(("biz_small_nm", "국밥"),))  # fmt: skip
    assert not any("좁히지 않아서" in t for t in _texts(d, "화북동 국밥집 매출 2024년 상반기"))
    d = _draft(ds="center:1-19", metric="pos_amt", period="M",
               targets=(("연동", "2024-01-01", "2024-06-30"),),
               filters=(("biz_mid_nm", "중식"),))  # fmt: skip
    assert not any("좁히지 않아서" in t for t in _texts(d, "연동 중국집 매출 2024년 상반기"))


@pytest.mark.parametrize(
    ("said", "place"),
    [("성산항에서 2024년 7월 행사 방문객", "«성산항»"), ("새별오름 2024년 3월 불놀이 방문객", "«새별오름»"),
     ("가시리마을 2024년 축제 방문객", "«가시리마을»"), ("노형오거리 2024년 방문객", "«노형오거리»"),
     ("애월 카페거리 2024년 방문객", "«카페거리»")],
)  # fmt: skip
def test_목록에_없는_작은_장소도_끝말로_찾는다(said, place):
    assert any(f"{place}만 따로 볼 수는 없어서" in t for t in _texts(_draft(), said, "info"))


@pytest.mark.parametrize(
    "said",
    ["애월 먹거리 축제 2024년 방문객", "애월 볼거리 2024년 방문객", "애월 주의사항 안내 2024년 방문객",
     "애월 2024년 방문객 오름으로 볼 수 있어?", "애월 우리마을 2024년 방문객", "애월 2024년 결항 뒤 방문객",
     "애월 2024년 거리두기 뒤 방문객"],
)  # fmt: skip
def test_장소가_아닌_끝말은_장소로_보지_않는다(said):
    """«먹거리·볼거리», «주의사항·결항», 앱 이름 «오름», «우리마을», «거리두기»는 장소가 아님."""
    assert not any("따로 볼 수는 없어서" in t for t in _texts(_draft(), said))


# ---------------------------------------------------------------- «N째 주»


def _week_draft(start, end, kind="single", name="서홍동"):
    return _draft(kind=kind, targets=((name, start, end),))


@pytest.mark.parametrize(
    ("start", "end"),
    [("2025-10-08", "2025-10-14"),  # 8~14일
     ("2025-10-06", "2025-10-12"),  # 1일이 든 월~일 주의 다음 주
     ("2025-10-13", "2025-10-19"),  # 첫 월요일(10/6)부터 센 둘째 주
     ("2025-10-11", "2025-10-12")],  # 그 주 안의 주말만
)  # fmt: skip
def test_셀_수_있는_어느_방식으로든_그_주이면_맞다고_본다(start, end):
    got = _texts(_week_draft(start, end), "2025년 10월 둘째 주 서홍동 올레 축제 방문객")
    assert not any("그 주가 아니에요" in t or "AI가 정했어요" in t for t in got)
    assert any(t.startswith("«10월 둘째 주»를 이렇게 봤어요") for t in got)


def test_그_주가_아니면_후보와_함께_알린다():
    got = _texts(
        _week_draft("2025-10-20", "2025-10-26"), "2025년 10월 둘째 주 서홍동 올레 축제 방문객", "warn"
    )
    assert (
        len(got) == 1 and "말씀하신 «10월 둘째 주»는 보통" in got[0] and "2025-10-08 ~ 2025-10-14" in got[0]
    )


@pytest.mark.parametrize(
    ("said", "start", "end", "ok"),
    [("2024년 2월 마지막 주 애월 행사 방문객", "2024-02-23", "2024-02-29", True),  # 윤년 마지막 7일
     ("2024년 2월 마지막 주 애월 행사 방문객", "2024-02-26", "2024-03-03", True),  # 마지막 날이 든 월~일 주
     ("2024년 2월 마지막 주 애월 행사 방문객", "2024-02-12", "2024-02-18", False),
     ("2024년 12월 첫째 주 애월 행사 방문객", "2024-11-25", "2024-12-01", True),  # 달을 넘는 월~일 주
     ("2024년 12월 첫 주 애월 행사 방문객", "2024-12-01", "2024-12-07", True)],
)  # fmt: skip
def test_마지막_주와_달을_넘는_첫째_주(said, start, end, ok):
    got = _texts(_week_draft(start, end, name="애월읍"), said)
    assert any("그 주가 아니에요" in t for t in got) is not ok


def test_그_달에_없는_다섯째_주나_달이_없는_주는_확인하지_않는다():
    """2025년 2월은 다섯째 주가 없음 → 맞는지 셀 수 없으니 «AI가 정했어요»로만. 달 없는 «둘째 주»도."""
    got = _texts(
        _week_draft("2025-02-24", "2025-02-28", name="애월읍"), "2025년 2월 다섯째 주 애월 행사 방문객"
    )
    assert not any("그 주가 아니에요" in t for t in got)
    got = _texts(_week_draft("2025-02-10", "2025-02-16", name="애월읍"), "애월 둘째 주 행사 2025년 방문객")
    assert any("AI가 정했어요" in t for t in got)


def test_작년_같은_말이면_계획의_해로_센다():
    got = _texts(_week_draft("2025-10-06", "2025-10-12"), "작년 10월 둘째 주 서홍동 축제 방문객")
    assert not any("그 주가 아니에요" in t for t in got)


# ---------------------------------------------------------------- 이상한 입력·모든 질문에 견딤


def _all_questions() -> list[str]:
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    qs = []
    for f in [*root.glob("golden/*_cases.jsonl"), *root.glob("holdout/cases*.jsonl")]:
        for line in f.read_text(encoding="utf-8").splitlines():
            c = json.loads(line)
            qs += [c.get("question", ""), *c.get("replies", [])]
    return [q for q in qs if q]


ODD = [
    "", " ", "???", "hello world 2024", "🙂🙂 애월", "[수치]원 들인 행사 효과", "1월 2월 3월 4월 5월 6월 7월",
    "애월" * 500, "0월 13월 32일 둘째 주", "13월 둘째 주", "2월 30일부터", "~~~",
    "부터 부터 뒤로", "집 집 집",
]  # fmt: skip
DRAFTS = [
    _draft(),
    _draft(kind="single", targets=(("대정읍", "2024-11-28", "2024-12-01"),)),
    _draft(kind="staggered",
           targets=(("구좌읍", "2024-03-01", "2024-03-31"), ("성산읍", "2024-04-01", "2024-04-30"))),
    _draft(ds="center:1-19", metric="pos_amt", period="M", targets=(("애월읍", "2024-01-01", "2024-06-30"),),
           filters=(("biz_mid_nm", "한식"),)),
]  # fmt: skip


def test_어떤_질문과_계획에도_오류_없이_문구가_온전하다():
    for said in [*_all_questions(), *ODD]:
        for d in DRAFTS:
            for n in plan_notes(d, said):
                assert n.level in ("warn", "info") and n.text
                assert not any(x in n.text for x in ("{", "}", "(으)", "을(를)", "은(는)", "None", "[]")), (
                    n.text
                )


def test_답한_되묻기_속_지역과_날짜는_확인된_것으로_본다():
    d = _draft(kind="single", targets=(("대정읍", "2024-11-28", "2024-12-01"),))
    said, asked = (
        "방어축제 효과 있었어? 2024년 응 맞아",
        "2024년 대정읍 방어축제가 11월 28일~12월 1일 맞나요?",
    )
    assert any("질문에 없던 지역" in t for t in _texts(d, said))  # 되묻기를 모르면 안내가 뜸
    got = [n.text for n in plan_notes(d, said, asked)]
    assert not any("질문에 없던 지역" in t or "AI가 정했어요" in t for t in got)
    # 날짜 불일치는 사용자 글로만: AI가 물은 2023년은 사용자가 말한 해로 치지 않음
    d2 = _draft(kind="single", targets=(("대정읍", "2023-11-24", "2023-11-26"),))
    got = [n.text for n in plan_notes(d2, "방어축제 2024년 효과", "2023년 방어축제였나요?")]
    assert any("계획 날짜와 달라요" in t for t in got)


# ---------------------------------------------------------------- 행사표 대조 (2026-11-09)


def _said_codes(draft, said, asked=""):
    from oreum.plan.notes import said_issues

    return [c for c, _ in said_issues(draft, said, asked)]


@pytest.mark.parametrize(
    ("start", "end", "bad"),
    [("2024-11-28", "2024-12-01", False), ("2025-11-20", "2025-11-23", False),
     ("2025-11-27", "2025-11-30", True),  # AI가 기억으로 1주 늦게 댐
     ("2026-11-19", "2026-11-22", False)],
)  # fmt: skip
def test_말한_행사의_날짜는_행사표와_대조한다(start, end, bad):
    d = _draft(kind="single", targets=(("대정읍", start, end),))
    codes = _said_codes(d, "작년 방어축제 때 대정읍 사람 늘었나요", asked="2025년 방어축제를 볼까요?")
    assert ("SAID_EVENT" in codes) is bad
    if bad:
        text = next(t for t in _texts(d, "작년 방어축제 때 대정읍 사람 늘었나요") if "행사표" in t)
        assert "2025-11-20~2025-11-23" in text and "2025-11-27 ~ 2025-11-30" in text


def test_사용자가_날짜를_말했으면_행사표보다_그_날짜가_먼저():
    d = _draft(kind="single", targets=(("대정읍", "2025-11-21", "2025-11-23"),))
    assert "SAID_EVENT" not in _said_codes(d, "방어축제 11월 21일~23일 대정읍 방문객")


def test_행사표에_없는_행사나_다른_지역은_대조하지_않는다():
    d = _draft(kind="single", targets=(("애월읍", "2025-11-27", "2025-11-30"),))
    assert "SAID_EVENT" not in _said_codes(d, "애월 방어축제 따라한 행사 효과")
    d = _draft(kind="single", targets=(("대정읍", "2025-10-01", "2025-10-05"),))
    assert "SAID_EVENT" not in _said_codes(d, "대정읍 마늘축제 효과")


# ------------------------------------------------ 말한 해보다 앞선 해부터 잡은 계획 (2026-11-18)


def test_말한_해보다_앞선_해부터_잡은_현황_계획은_날짜가_다르다고_알린다():
    """골든 P-37 «2025년 구좌읍 방문객은 전년보다 늘었나 줄었나»: AI가 6번 중 4번 기간을 2024-01-01 ~
    2025-12-31로 잡았음. 오름은 보는 기간을 그 앞의 같은 길이와 비교하므로 «2024~2025년 대 2022~2023년»이
    되어 물은 것과 다른 답이 나옴. 전에는 말한 해(2025)가 계획에 들어 있기만 하면 통과였음."""
    said = "2025년 구좌읍 방문객은 전년보다 늘었나 줄었나"
    wide = _draft(kind="status", targets=(("구좌읍", "2024-01-01", "2025-12-31"),))
    assert "SAID_DATE" in _said_codes(wide, said)
    text = next(t for t in _texts(wide, said) if "앞선" in t)
    assert "2025년" in text and "2024년" in text
    right = _draft(kind="status", targets=(("구좌읍", "2025-01-01", "2025-12-31"),))
    assert "SAID_DATE" not in _said_codes(right, said)


@pytest.mark.parametrize(
    ("said", "start", "end"),
    [
        (
            "2025년 1월까지 여섯 달 동안 한림읍 방문인구",
            "2024-08-01",
            "2025-01-31",
        ),  # «까지»
        ("2024년 11월부터 2025년 2월까지 애월읍 방문인구", "2024-11-01", "2025-02-28"),  # 두 해를 모두 말함
        ("2025년 2월 기준 최근 1년 성산읍 방문인구", "2024-03-01", "2025-02-28"),  # «최근 1년»
        ("2024년 겨울 한림읍 방문인구", "2024-12-01", "2025-02-28"),  # 뒤 해로 넘어가는 것은 보지 않음
        ("한림읍 방문인구 요즘 어때", "2025-09-01", "2026-08-31"),  # 해를 말하지 않음
    ],
)
def test_앞_해에서_시작하는_것이_맞는_계획은_걸리지_않는다(said, start, end):
    d = _draft(kind="status", targets=(("한림읍", start, end),))
    assert "SAID_DATE" not in _said_codes(d, said, asked="한림읍")
