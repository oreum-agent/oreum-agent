"""AI가 사용자에게 묻지 않고 정한 것을 계획 확인 화면에 알리는 안내 (2026-11-08).

계획 프롬프트의 규칙(기간이 없으면 최근 12개월, «~부터»는 그 달 말일까지 등)으로 AI가 정한 것은
확인 카드에 날짜·지표로만 보여서, 사용자가 말한 것인지 AI가 정한 것인지 알 수 없었습니다.

AI에게 적게 하지 않고 코드가 질문과 계획을 견줘 찾습니다. AI가 적으면 실제 계획과 다르거나
빠질 수 있기 때문입니다. 낱말로 찾으므로 잘못 걸릴 수 있어서, 문구는 «안 됩니다»가 아니라
«이렇게 정했어요»로 씁니다. 화면을 그릴 때마다 지금 계획으로 다시 계산합니다
(사용자가 확인 화면에서 거르기를 더하면 안내가 사라짐).

- warn(노란색): 알리지 않으면 사용자가 결과를 잘못 읽는 것 — 업종 빠짐, «부터», «효과»만, 기간 기본값
- info(회색): 결과는 맞지만 생각과 다를 수 있는 것
  — 계절 범위, 읍면동보다 작은 곳, «매출»→카드, «사람»→방문인구
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from oreum.plan.check import EFFECT_KINDS
from oreum.plan.mask import DATE_PATTERNS
from oreum.schema.plan import PlanDraft
from oreum.spec import get_spec, metric_label

# 업종·메뉴 낱말. 뒤에 «거리·길·골목»이 붙으면 장소 이름(«카페거리»), «축제·행사»가 붙으면 행사 이름
# («커피축제», 실제 AI 기록 H-02)이라 뺍니다.
BIZ_WORDS = [
    "한식", "중식", "일식", "양식", "분식", "카페", "커피", "치킨", "피자", "햄버거", "베이커리",
    "빵집", "제과", "횟집", "해산물", "고깃집", "흑돼지", "주점", "술집", "호프", "숙박", "호텔",
    "펜션", "편의점", "마트",
    "면세점", "미용", "약국", "정육점", "철물점", "꽃집",
]  # fmt: skip
_BIZ = re.compile(rf"({'|'.join(BIZ_WORDS)})(?!\s*(?:거리|길|골목|축제|페스티벌|행사|박람회|투어))")
# 같은 업종을 가리키는 말 (좁히기에 «카페»가 있으면 질문의 «커피»는 빠진 것이 아님)
_BIZ_SAME = [
    {"카페", "커피"}, {"빵집", "베이커리", "제과"}, {"주점", "술집", "호프"}, {"숙박", "호텔", "펜션"},
    {"고깃집", "흑돼지"}, {"횟집", "해산물"}, {"중식", "중국집"}, {"편의점", "마트"},
]  # fmt: skip
# 목록에 없는 업종은 끝말로 찾음 («국밥집», «옷가게», «정육점»). 앞에 한글이 붙은 낱말 전체만.
# 예외: «모집·편집» 같은 낱말, «우리 가게·동네 식당»처럼 업종이 아닌 앞말,
# «한식당»처럼 목록 낱말이 든 것(중복)
_BIZ_SUFFIX = re.compile(
    r"(?<![가-힣])([가-힣]{1,6}?)(집|식당|가게|전문점|음식점)"
    r"(?=들|이|은|는|을|를|에|의|도|만|과|와|이랑|사장|매출|장사|손님|쪽|[^가-힣]|$)"
)
_BIZ_SUFFIX_STOP = {
    "모", "수", "편", "채", "밀", "결", "소", "시", "처갓", "우리", "그", "이", "저", "동네", "근처",
    "주변", "모든", "여러", "작은", "큰", "새", "아는", "단골", "일반", "개인", "맛", "밥", "가게",
    "남의", "옆", "앞", "뒤", "우리동네", "요즘", "다른", "어느", "무슨",
}  # fmt: skip
# 목록에 없는 작은 장소도 끝말로 («성산항», «새별오름», «가시리마을», «노형오거리»)
_PLACE_SUFFIX = re.compile(
    r"(?<![가-힣])([가-힣]{2,6}?)(항|오름|마을|거리)"
    r"(?=에서|에|의|은|는|을|를|과|이|도|근처|앞|주변|쪽|일대|[^가-힣]|$)"
)
_PLACE_SUFFIX_STOP = ("사", "조", "먹", "볼", "즐길", "놀", "일", "살", "깃", "우리", "이야기", "구경", "할")
# «10월 둘째 주». 주를 세는 법이 여럿이라 어느 하나에 들면 맞다고 봄
# (1~7일 단위 / 1일이 든 월~일 주부터 / 첫 월요일부터)
_WEEK = re.compile(r"(\d{1,2})\s*월\s*(첫|둘|셋|넷|다섯|마지막)\s*(?:째|번째)?\s*주")
_NTH = {"첫": 1, "둘": 2, "셋": 3, "넷": 4, "다섯": 5}
_FOREIGN = re.compile(r"외국인|해외|중국인?\s*(?:관광객|단체)|중국\s*단체|일본인|인바운드")
# 끝이 열린 말 («~부터», «문 연 뒤로», «이후로»).
# 실제 AI 기록 S-16: «9/2 문 열었는데 그 뒤로» → 끝날을 AI가 정함 (9/30 또는 12/31)
_OPEN_END = re.compile(r"부터|뒤로|이후로?|다음부터|연\s*뒤")
# 날짜·기간을 말한 것으로 보는 말 (숫자 날짜는 mask.DATE_PATTERNS)
_TIME_WORDS = re.compile(
    r"상반기|하반기|분기|(?<!돌)봄|여름|가을|겨울|작년|올해|지난해|재작년|내년|연말|연초|월말|월초|"
    r"명절|설날|추석|연휴|방학|최근\s*\d|\d+\s*(?:개월|주|달|년)|한\s*(?:달|해)"
)
_SEASONS = {
    "봄": ("(?<!돌)봄", "3~5월"),
    "여름": ("여름", "7~8월"),
    "가을": ("가을", "9~11월"),
    "겨울": ("겨울", "12~2월"),
}
_MONTH = re.compile(r"\d{1,2}\s*(?:월|~\s*\d{1,2}\s*월)")
# «야시장»·«시장님»은 행사·사람이라 뺌 (골든 P-06)
_PLACE_WORDS = re.compile(r"해변|해수욕장|(?<!야)시장(?!님)|상권|공항|항구|포구|올레|공원|해안도로|관광지")
_METRIC_WORDS = re.compile(
    r"사람|방문|인구|유동|손님|관광객|북적|붐비|매출|소비|카드|장사|결제|판매|가게|상인|거주|근무|직장"
)
_PEOPLE_ONLY = re.compile(r"사람|인구|유동")
_PEOPLE_KIND = re.compile(r"방문|관광객|손님|거주|사는|근무|일하는|직장")
_SALES = re.compile(r"매출|소비|장사|결제")


@dataclass(frozen=True)
class Note:
    level: Literal["warn", "info"]
    text: str


def _josa(word: str, pair: str) -> str:
    """받침에 맞는 조사: _josa("방문인구", "을를") → "방문인구를". 한글이 아니면 받침 없음으로 봅니다."""
    last = word.rstrip("»)")[-1:]
    code = ord(last) - 0xAC00 if last else -1
    jong = code % 28 if 0 <= code < 11172 else 0
    if pair == "으로":
        return word + ("으로" if jong not in (0, 8) else "로")  # ㄹ 받침은 «로»
    return word + (pair[0] if jong else pair[1])


def says_time(text: str) -> bool:
    return any(re.search(p, text) for p in DATE_PATTERNS) or bool(_TIME_WORDS.search(text))


def _biz_column(ds_id: str) -> str | None:
    """업종 범주 칸 (카드 biz_nm, 외식업 포스 biz_mid_nm). 없으면 None (허브 데이터 등)."""
    cols = [
        c.en
        for c in get_spec(ds_id).columns
        if c.role == "dim" and c.en.startswith("biz") and c.en.endswith("nm")
    ]
    return cols[0] if cols else None


_DAY = re.compile(r"\d{1,2}\s*일|(?<!\d)(?:1[0-2]|0?[1-9])\s*[/.]\s*\d{1,2}|~\s*\d{1,2}")
_SAID_MONTH = re.compile(
    r"(?<![\d.])(1[0-2]|0?[1-9])\s*(?:월|/\s*\d{1,2})|\d{4}\s*[.\-/]\s*(1[0-2]|0?[1-9])(?!\d)"
)
_SAID_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)|(?<!\d)'?(\d{2})\s*년")


def _said_dates(said: str) -> tuple[set[int], set[int]]:
    """사용자가 숫자로 말한 연도·달. «3개월»·금액 속 숫자는 잡지 않습니다."""
    months = {int(a or b) for a, b in _SAID_MONTH.findall(said)}
    years = {int(a) if a else 2000 + int(b) for a, b in _SAID_YEAR.findall(said)}
    return years, months


# 앞 해에서 시작하는 것이 맞을 수 있는 말: «2025년 1월까지 여섯 달», «2월 기준 최근 1년», «11월부터 …»
_SPAN_WORDS = re.compile(r"까지|부터|최근|동안|개월|반년|분기|년간|년\s*치")


def _earlier_year(draft: PlanDraft, said: str, years: set[int]) -> tuple[int, int] | None:
    """사용자가 말한 해보다 앞선 해부터 계획 기간을 잡았으면 (말한 가장 이른 해, 계획이 시작한 해).

    골든 P-37 «2025년 구좌읍 방문객은 전년보다 늘었나»: AI가 «전년»을 기간에 넣어 2024-01-01 ~ 2025-12-31로
    잡았음 (6번 중 4번, 2026-11-18). 오름은 보는 기간을 그 앞의 같은 길이와 비교하므로 물은 것과 다른 비교가
    됨. 전에는 말한 해가 계획에 하나라도 들어 있으면 통과였음. «~까지 여섯 달»처럼 기간의 끝이나 길이를
    말한 글은 앞 해에서 시작하는 것이 맞을 수 있어 보지 않습니다.
    뒤 해로 넘어가는 것(«2024년 겨울»)도 보지 않습니다.
    """
    if not years or not draft.targets or _SPAN_WORDS.search(said):
        return None
    first, stated = min(t.start.year for t in draft.targets), min(years)
    return (stated, first) if first < stated else None


def _plan_months(draft: PlanDraft) -> set[tuple[int, int]]:
    out = set()
    for t in draft.targets:
        y, m = t.start.year, t.start.month
        while (y, m) <= (t.end.year, t.end.month):
            out.add((y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _stem(emd_nm: str) -> str:
    """«애월읍»→«애월», «용담2동»→«용담». 한 글자가 되면(«연동») 이름 그대로."""
    stem = re.sub(r"\d*[읍면동]$", "", emd_nm)
    return stem if len(stem) >= 2 else emd_nm


def _open_end_unstated(said: str) -> bool:
    """«~부터»·«뒤로» 뒤에 끝날이 없음 («11월 28일부터 12월 1일»은 끝날을 말한 것)."""
    if "까지" in said or "~" in said:
        return False
    for m in _OPEN_END.finditer(said):
        rest = said[m.end() : m.end() + 25]
        if not any(re.search(p, rest) for p in DATE_PATTERNS):
            return True
    return False


def _spans(draft: PlanDraft) -> str:
    """사건 기간. 지역마다 다르면(차례로 시작) 지역 이름을 붙여 모두 (예전엔 첫 지역만, 골든 P-11)."""
    spans = {(t.start, t.end) for t in draft.targets}
    if len(spans) == 1:
        a, b = spans.pop()
        return f"{a} ~ {b}"
    return ", ".join(f"{t.emd_nm} {t.start} ~ {t.end}" for t in draft.targets)


def _biz_found(said: str) -> list[str]:
    """질문 속 업종 말 (목록 + 끝말). 끝말로 찾은 것은 목록 낱말이 들어 있으면 뺍니다 («한식당»→«한식»)."""
    words = list(dict.fromkeys(_BIZ.findall(said)))
    for core, suffix in _BIZ_SUFFIX.findall(said):
        word = core + suffix
        if core in _BIZ_SUFFIX_STOP or any(w in word for w in BIZ_WORDS) or word in words:
            continue
        words.append(word)
    return words


def _place_found(said: str) -> str | None:
    m = _PLACE_WORDS.search(said)
    if m:
        return m.group()
    for core, suffix in _PLACE_SUFFIX.findall(said):
        if suffix == "항" and (core.endswith(("사", "조")) or len(core) < 2):  # «주의사항»·«조항»
            continue
        if suffix == "거리" and core.endswith(_PLACE_SUFFIX_STOP):  # «먹거리»·«볼거리»
            continue
        if core in ("우리", "이", "그", "저", "다른", "어느"):
            continue
        return core + suffix
    return None


def _week_windows(year: int, month: int, nth: str) -> list[tuple[date, date]]:
    """«{month}월 {nth}째 주»로 읽을 수 있는 7일 구간들. 그 달에 없는 주(«다섯째 주»가 없는 달)는 빈 목록."""
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    week = timedelta(days=7)
    if nth == "마지막":
        mon_last = last - timedelta(days=last.weekday())
        full_last = mon_last - week if mon_last + timedelta(days=6) > last else mon_last
        return [(last - timedelta(days=6), last), (mon_last, mon_last + timedelta(days=6)),
                (full_last, full_last + timedelta(days=6))]  # fmt: skip
    n = _NTH[nth]
    out = []
    block = first + week * (n - 1)  # 1~7일, 8~14일 …
    if block <= last:
        out.append((block, min(block + timedelta(days=6), last)))
    mon1 = first - timedelta(days=first.weekday()) + week * (n - 1)  # 1일이 든 월~일 주부터
    if mon1 <= last:
        out.append((mon1, mon1 + timedelta(days=6)))
    full = first + timedelta(days=(7 - first.weekday()) % 7) + week * (n - 1)  # 첫 월요일부터
    if full <= last:
        out.append((full, full + timedelta(days=6)))
    return out


def _week_check(draft: PlanDraft, said: str) -> tuple[str, list[tuple[date, date]], bool] | None:
    """(«10월 둘째 주», 읽을 수 있는 구간들, 계획이 그중 하나 안에 드는가).
    주 표현이 없거나 셀 수 없으면 None."""
    m = _WEEK.search(said)
    if not m or not draft.targets:
        return None
    month, nth = int(m.group(1)), m.group(2)
    if not 1 <= month <= 12:
        return None
    years, _ = _said_dates(said)
    year = next(iter(years)) if len(years) == 1 else draft.targets[0].start.year  # «작년»은 계획의 해
    wins = _week_windows(year, month, nth)
    if not wins:
        return None
    ok = all(any(a <= t.start and t.end <= b for a, b in wins) for t in draft.targets)
    return re.sub(r"\s+", " ", m.group()), wins, ok


def _full_months(draft: PlanDraft) -> bool:
    return all(t.start.day == 1 and (t.end + timedelta(days=1)).day == 1 for t in draft.targets)


def said_issues(draft: PlanDraft, said: str, asked: str = "") -> list[tuple[str, str]]:
    """사용자가 말한 것과 계획이 어긋나거나, 말하지 않은 지역·행사 날짜를 AI가 정한 것.
    [(코드, 사용자에게 보일 문장)]. 코드: SAID_DATE(말한 날짜와 다름), SAID_REGION, SAID_DAYS.

    asked: 사용자가 답한 AI 되묻기의 질문 글. «대정읍 방어축제가 11/28~12/1 맞나요?»에 답했으면
    그 지역·날짜는 확인된 것으로 봅니다 (대화 골든 D-13: 이미 물은 대정읍을 또 물었음). 선택지는 넣지 않음
    (고르지 않은 선택지까지 확인한 것이 되므로). 말한 날짜와 다른지는 사용자 글로만 봅니다."""
    from oreum.report import messages as msg

    out: list[tuple[str, str]] = []
    years, months = _said_dates(said)
    plan = _plan_months(draft)
    if plan and (
        (years and not any(y in years for y, _ in plan)) or (months and not any(m in months for _, m in plan))
    ):
        said_txt = ", ".join([*(f"{y}년" for y in sorted(years)), *(f"{m}월" for m in sorted(months))])
        out.append(("SAID_DATE", msg.NOTE_DATE_MISMATCH.format(said=said_txt)))
    elif early := _earlier_year(draft, said, years):  # 말한 해는 들어 있지만 그보다 앞선 해부터 잡음
        out.append(("SAID_DATE", msg.NOTE_YEAR_EARLIER.format(said=early[0], first=early[1])))
    known = f"{said} {asked}"
    guessed = [t.emd_nm for t in draft.targets if _stem(t.emd_nm) not in known]
    if guessed:
        out.append(("SAID_REGION", msg.NOTE_REGION_GUESS.format(names=_josa(", ".join(guessed), "은는"))))
    week = _week_check(draft, said)
    if week and not week[2]:
        cands = " 또는 ".join(f"{a} ~ {b}" for a, b in dict.fromkeys(week[1]))
        out.append(
            ("SAID_DATE", msg.NOTE_WEEK_MISMATCH.format(week=week[0], cands=cands, span=_spans(draft)))
        )
    elif (draft.kind in EFFECT_KINDS and draft.targets and not week and not _full_months(draft)
          and not _DAY.search(known)):  # fmt: skip
        out.append(("SAID_DAYS", msg.NOTE_DAYS_GUESS.format(span=_spans(draft))))
    if ev := _event_mismatch(draft, said, known):
        out.append(("SAID_EVENT", msg.NOTE_EVENT_TABLE.format(name=ev[0], dates=ev[1], span=_spans(draft))))
    return out


def _event_mismatch(draft: PlanDraft, said: str, known: str) -> tuple[str, str] | None:
    """말한 행사가 행사표에 있는데, 그 행사 지역의 계획 날짜가 행사표의 어느 해와도 다름.
    → (이름, 행사표 날짜들).
    사용자가 날짜(일)를 직접 말했으면 그 날짜가 먼저라 보지 않습니다 (SAID_DATE가 봄)."""
    from oreum.data import refs

    if draft.kind not in EFFECT_KINDS or _DAY.search(said):
        return None
    for alias, g in refs.event_groups().items():
        names = {w for a in g["alias"] for w in a.split()}
        if not any(w in known for w in names):
            continue
        spans = {(r.start, r.end) for r in g.itertuples()}
        mine = [t for t in draft.targets if t.emd_nm in set(g["emd_nm"])]
        if mine and not any((t.start, t.end) in spans for t in mine):
            return alias, ", ".join(f"{a}~{b}" for a, b in sorted(spans))
    return None


# ---------------------------------------------------------------- 되묻기에서 주제가 바뀜 (2026-11-16)
# «들불축제 때 사람 얼마나 왔어요» → 되묻기에서 «2025년 방어축제(대정읍) 때 방문객 보기»를 고름 → 계획은
# 대정읍인데 보고서 제목과 AI 설명은 처음 질문의 들불축제를 썼음. 바뀐 계획은 질문 글에 답을 붙여 둡니다.
_EVENT_WORD = re.compile(r"[가-힣]{1,8}(?:축제|문화제|페스티벌|박람회)")


def _regions_in(text: str) -> set[str]:
    """글에 나온 읍면동 (끝 글자를 뗀 이름으로도 찾음: «애월» → 애월읍)."""
    from oreum.data import refs

    after = r"(?=[읍면동]|에서|에|의|은|는|이|가|과|와|도|[^가-힣]|$)"  # «오라고»·«중앙로»는 지역이 아님
    return {
        n for n in refs.emd()["emd_nm"] if n in text or re.search(re.escape(_stem(n)) + after, text)
    }  # fmt: skip


def topic_changed(draft: PlanDraft, first: str, later: str) -> bool:
    """처음 질문이 말한 지역·행사가 되묻기 답에서 다른 것으로 바뀌었는가.

    처음 질문에 없던 것을 답에서 «정한» 것(«방어축제 효과» → «대정읍»)은 바뀐 것이 아닙니다.
    - 처음 질문이 읍면동을 말했는데 계획의 지역이 그중 어느 것도 아님
    - 처음 질문이 행사(«…축제»)를 말했는데 답이 다른 행사를 말함
    - 처음 질문의 행사가 행사표에 있는데 계획의 지역이 그 행사 지역이 아님
    """
    from oreum.data import refs

    if not later.strip() or not draft.targets:
        return False
    plan = {t.emd_nm for t in draft.targets}
    said = _regions_in(first)
    if said and not said & plan:
        return True
    events = set(_EVENT_WORD.findall(first))
    if events and any(not any(w in e or e in w for e in events) for w in _EVENT_WORD.findall(later)):
        return True
    for g in refs.event_groups().values():
        names = {w for a in g["alias"] for w in a.split()}
        if any(w in first for w in names) and not set(g["emd_nm"]) & plan:
            return True
    return False


def topic_answer(answers: list[str]) -> str:
    """바뀐 주제를 말한 답 하나. 되묻기 답을 모두 붙이면 «2025년이요 / 잘 모르겠어요 / …»까지 보고서
    제목에 찍혀서(2026-11-17 실제 AI로 돌려 확인), 지역이나 행사를 말한 마지막 답만 씁니다.
    그런 답이 없으면 모두 이어 붙입니다."""
    named = [a for a in answers if _regions_in(a) or _EVENT_WORD.findall(a)]
    return named[-1].strip() if named else " / ".join(answers)


def changed_question(first: str, later: str) -> str:
    """바뀐 계획의 질문 글: «처음 질문 (되묻기에서 바꿈: 답)»."""
    from oreum.report import messages as msg

    return msg.QUESTION_CHANGED.format(first=first, answer=later.strip())


def split_changed(question: str) -> tuple[str, str | None]:
    """changed_question의 반대: (처음 질문, 답). 바뀐 계획이 아니면 (질문, None)."""
    from oreum.report import messages as msg

    head, tail = msg.QUESTION_CHANGED.split("{answer}")
    mark = head.replace("{first}", "")
    if mark in question and question.endswith(tail):
        first, answer = question[: len(question) - len(tail)].split(mark, 1)
        return first, answer
    return question, None


def stale_words(question: str) -> list[str]:
    """바뀐 계획에서, 처음 질문에만 있고 답에는 없는 행사·읍면동 이름 (실제 분석 대상이 아닌 이름).
    AI 설명이 이 이름으로 결과를 말하면 틀린 설명입니다 (oreum.llm.explain)."""
    first, answer = split_changed(question)
    if answer is None:
        return []
    events = [w for w in dict.fromkeys(_EVENT_WORD.findall(first)) if w not in answer]
    regions = sorted(n for n in _regions_in(first) if _stem(n) not in answer)
    return [*events, *regions]


# 계획 루프에서 AI에게 돌려줄 지시 (사용자에게 보이는 문장이 아님)
_SAID_FIX = {
    "SAID_DATE": ("사용자가 말한 날짜와 계획 날짜가 다릅니다. "
                  "사용자가 말한 연도·달·주로 targets 날짜를 고치세요. "
                  "말한 날짜로 분석할 수 없으면 ask_user로 알리세요.", "사용자가 말한 날짜로 targets를 고침"),
    "SAID_REGION": ("질문과 답에 없는 읍면동을 계획에 넣었습니다. 행사·장소 이름으로 짐작했다면 "
                    "ask_user로 그 읍면동이 맞는지 물으세요 (선택지에 짐작한 읍면동을 넣음).",
                    "ask_user로 짐작한 읍면동이 맞는지 확인"),
    "SAID_DAYS": ("사용자가 행사 날짜를 말하지 않았는데 계획에 날짜를 정했습니다. 알고 있는 날짜라도 "
                  "ask_user로 그 날짜가 맞는지 확인받으세요 (선택지에 아는 날짜를 넣음).",
                  "ask_user로 행사 날짜 확인"),
    "SAID_EVENT": ("사용자가 말한 행사가 머리말의 행사표에 있는데, 계획 날짜가 행사표의 어느 해 날짜와도 "
                   "다릅니다. 사용자가 말한 해의 행사표 날짜로 targets를 고치고, 어느 해인지 모르면 "
                   "ask_user로 행사표의 해들을 선택지로 주세요.", "행사표 날짜로 targets를 고침"),
}  # fmt: skip


def said_problems(draft: PlanDraft, said: str, skip: set[str] = frozenset(), asked: str = "") -> list:
    """계획 루프용: said_issues를 plan_check 문제(error)로. skip에 든 코드는 빼서 한 대화에 한 번만 돌려줍니다
    (사용자가 «응»처럼 답해 지역 이름이 글에 없어도 다시 막혀 같은 질문을 되풀이하지 않게)."""
    from oreum.schema.plan import Problem

    out, seen = [], set()
    for code, text in said_issues(draft, said, asked):
        if code in skip or code in seen:
            continue
        seen.add(code)
        detail, suggest = _SAID_FIX[code]
        out.append(Problem(code=code, severity="error", field="targets",
                           detail=f"{detail} (화면 안내: {text})", suggest=[suggest]))  # fmt: skip
    return out


def plan_notes(
    draft: PlanDraft, said: str, asked: str = "", moved: tuple[date, date] | None = None
) -> list[Note]:
    """said: 사용자가 이번 계획에서 쓴 글 전부 (처음 질문 + 되묻기에 답한 글). warn을 앞에 둡니다.
    moved: 계획 루프가 기간을 자료가 있는 최근 기간으로 당겼으면 그 (시작, 끝) (LoopResult.moved)."""
    from oreum.report import messages as msg

    notes: list[Note] = []
    ds = draft.dataset_ids[0]
    where = ", ".join(t.emd_nm for t in draft.targets) or msg.FORM_ISLAND
    metric = _josa(metric_label(ds, draft.metric_id), "을를")

    # 0. AI가 실수했을 때 사용자가 알아챌 마지막 기회 (실제 AI 기록 D-13·D-14·D-16·D-17)
    #    같은 판단을 계획 루프도 써서 AI가 제출 전에 고치거나 묻습니다 (said_problems)
    week = _week_check(draft, said)
    for _code, text in said_issues(draft, said, asked):
        notes.append(Note("warn", text))
    if split_changed(draft.question)[1] is not None:  # 되묻기에서 지역·행사가 처음 질문과 달라짐
        notes.append(Note("warn", msg.NOTE_CHANGED.format(what=f"{where}, {_spans(draft)}")))

    # 1. 업종을 말했는데 좁히지 않음 (허브 데이터라 못 좁힘 / 맞는 칸이 없어 AI가 거르기를 뺌)
    kept = " ".join(f.contains for f in draft.filters)

    def covered(w: str) -> bool:
        return any(x in kept for x in next((g for g in _BIZ_SAME if w in g), {w}))

    def covered_any(w: str) -> bool:  # 끝말로 찾은 «국밥집»은 좁히기 «국밥»이면 넣은 것
        core = re.sub(r"(집|식당|가게|전문점|음식점)$", "", w)
        return covered(w) or (
            bool(core) and any(core in f.contains or f.contains in core for f in draft.filters)
        )

    missed = [w for w in _biz_found(said) if not covered_any(w)]
    if missed:
        words = "·".join(f"«{w}»" for w in missed)
        if _biz_column(ds) is None:
            text = msg.NOTE_BIZ_HUB
        else:  # 이미 다른 조건으로 좁혔으면 «전체 업종»이 아님 (화면 확인에서 찾음)
            text = msg.NOTE_BIZ_PARTIAL if draft.filters else msg.NOTE_BIZ_CENTER
        kept_txt = "·".join(f"«{f.contains}»" for f in draft.filters)
        notes.append(Note("warn", text.format(words=words, words_ro=_josa(words, "으로"), where=where,
                                              metric=metric, kept=kept_txt)))  # fmt: skip

    # 2. 끝이 열린 말(«~부터», «문 연 뒤로»)만 있고 끝날이 없음 → 끝날을 AI가 정함
    #    (규칙: «~부터»는 그 달 말일까지. 계속하는 사업이면 한 달짜리 행사로 판정됨)
    if draft.kind in EFFECT_KINDS and draft.targets and _open_end_unstated(said):
        notes.append(Note("warn", msg.NOTE_FROM.format(span=_spans(draft))))

    # 2-1. 외국인을 물었는데 데이터가 내국인만 셈 (허브 유동인구·센터 유동인구는 «내국인»)
    if _FOREIGN.search(said) and "내국인" in get_spec(ds).name_ko:
        notes.append(Note("warn", msg.NOTE_FOREIGN))

    # 3. 무엇을 볼지 말하지 않아 방문인구로 정함 («효과»만)
    if draft.kind in EFFECT_KINDS and not _METRIC_WORDS.search(said) and draft.metric_id == "pop_visit":
        notes.append(Note("warn", msg.NOTE_EFFECT_ONLY))

    # 4. 현황인데 기간을 말하지 않아 AI가 정함 (규칙: 지난달까지 최근 12개월)
    #    계획이 자료 끝을 넘어 코드가 자료가 있는 최근 기간으로 당겼으면(moved) 그렇게 알림 (2026-11-16)
    if draft.kind == "status" and draft.targets and not says_time(said):
        a, b = min(t.start for t in draft.targets), max(t.end for t in draft.targets)
        if moved == (a, b):
            whole = a.day == 1 and (b + timedelta(days=1)).day == 1
            months = (b.year - a.year) * 12 + b.month - a.month + 1
            length = f"{months}개월" if whole else f"{(b - a).days + 1}일"
            notes.append(Note("warn", msg.NOTE_PERIOD_RECENT.format(length=length, start=a, end=b)))
        else:
            notes.append(Note("warn", msg.NOTE_NO_PERIOD.format(start=a, end=b)))

    # 5. 계절을 정해진 달로 봄 (현황·제주 전체·계절 내내 이어진 사업에만 쓰는 규칙)
    if draft.kind in ("status", "islandwide") and not _MONTH.search(said):  # 달을 말했으면 그 달 (H-08)
        for word, (pat, months) in _SEASONS.items():
            if re.search(pat, said):
                notes.append(
                    Note("info", msg.NOTE_SEASON.format(word=_josa(f"«{word}»", "은는"), months=months))
                )

    # 6. 읍면동보다 작은 곳은 따로 볼 수 없어 그 읍면동 전체
    place = _place_found(said)
    if place and draft.targets:
        notes.append(Note("info", msg.NOTE_PLACE.format(place=place, where=where)))
    if week and week[2]:  # 주를 세는 법이 여럿이라 어떻게 읽었는지 알림
        notes.append(Note("info", msg.NOTE_WEEK_READ.format(week=week[0], span=_spans(draft))))

    # 7. «매출»을 카드 매출로 (외식업 포스도 있음)
    if _SALES.search(said) and draft.metric_id.startswith("card") and "카드" not in said:
        notes.append(Note("info", msg.NOTE_SALES_CARD))

    # 8. «사람»을 방문인구로 (거주·근무인구도 있음)
    if draft.metric_id == "pop_visit" and _PEOPLE_ONLY.search(said) and not _PEOPLE_KIND.search(said):
        notes.append(Note("info", msg.NOTE_PEOPLE))
    return notes
