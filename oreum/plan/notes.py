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

import re
from dataclasses import dataclass
from datetime import timedelta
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
    "면세점", "미용", "약국",
]  # fmt: skip
_BIZ = re.compile(rf"({'|'.join(BIZ_WORDS)})(?!\s*(?:거리|길|골목|축제|페스티벌|행사|박람회|투어))")
# 같은 업종을 가리키는 말 (좁히기에 «카페»가 있으면 질문의 «커피»는 빠진 것이 아님)
_BIZ_SAME = [
    {"카페", "커피"}, {"빵집", "베이커리", "제과"}, {"주점", "술집", "호프"}, {"숙박", "호텔", "펜션"},
    {"고깃집", "흑돼지"}, {"횟집", "해산물"},
]  # fmt: skip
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


def _says_time(text: str) -> bool:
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


def _full_months(draft: PlanDraft) -> bool:
    return all(t.start.day == 1 and (t.end + timedelta(days=1)).day == 1 for t in draft.targets)


def plan_notes(draft: PlanDraft, said: str) -> list[Note]:
    """said: 사용자가 이번 계획에서 쓴 글 전부 (처음 질문 + 되묻기에 답한 글). warn을 앞에 둡니다."""
    from oreum.report import messages as msg

    notes: list[Note] = []
    ds = draft.dataset_ids[0]
    where = ", ".join(t.emd_nm for t in draft.targets) or msg.FORM_ISLAND
    metric = _josa(metric_label(ds, draft.metric_id), "을를")

    # 0. AI가 실수했을 때 사용자가 알아챌 마지막 기회 (실제 AI 기록 D-13·D-14·D-16·D-17)
    years, months = _said_dates(said)
    plan = _plan_months(draft)
    if plan and (
        (years and not any(y in years for y, _ in plan)) or (months and not any(m in months for _, m in plan))
    ):
        said_txt = ", ".join([*(f"{y}년" for y in sorted(years)), *(f"{m}월" for m in sorted(months))])
        notes.append(Note("warn", msg.NOTE_DATE_MISMATCH.format(said=said_txt)))
    guessed = [t.emd_nm for t in draft.targets if _stem(t.emd_nm) not in said]
    if guessed:
        names = ", ".join(guessed)
        notes.append(Note("warn", msg.NOTE_REGION_GUESS.format(names=_josa(names, "은는"))))
    if draft.kind in EFFECT_KINDS and draft.targets and not _full_months(draft) and not _DAY.search(said):
        notes.append(Note("warn", msg.NOTE_DAYS_GUESS.format(span=_spans(draft))))

    # 1. 업종을 말했는데 좁히지 않음 (허브 데이터라 못 좁힘 / 맞는 칸이 없어 AI가 거르기를 뺌)
    kept = " ".join(f.contains for f in draft.filters)

    def covered(w: str) -> bool:
        return any(x in kept for x in next((g for g in _BIZ_SAME if w in g), {w}))

    missed = list(dict.fromkeys(w for w in _BIZ.findall(said) if not covered(w)))
    if missed:
        words = "·".join(f"«{w}»" for w in missed)
        text = msg.NOTE_BIZ_HUB if _biz_column(ds) is None else msg.NOTE_BIZ_CENTER
        notes.append(Note("warn", text.format(words=words, words_ro=_josa(words, "으로"), where=where,
                                              metric=metric)))  # fmt: skip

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
    if draft.kind == "status" and draft.targets and not _says_time(said):
        a, b = min(t.start for t in draft.targets), max(t.end for t in draft.targets)
        notes.append(Note("warn", msg.NOTE_NO_PERIOD.format(start=a, end=b)))

    # 5. 계절을 정해진 달로 봄 (현황·제주 전체·계절 내내 이어진 사업에만 쓰는 규칙)
    if draft.kind in ("status", "islandwide") and not _MONTH.search(said):  # 달을 말했으면 그 달 (H-08)
        for word, (pat, months) in _SEASONS.items():
            if re.search(pat, said):
                notes.append(
                    Note("info", msg.NOTE_SEASON.format(word=_josa(f"«{word}»", "은는"), months=months))
                )

    # 6. 읍면동보다 작은 곳은 따로 볼 수 없어 그 읍면동 전체
    place = _PLACE_WORDS.search(said)
    if place and draft.targets:
        notes.append(Note("info", msg.NOTE_PLACE.format(place=place.group(), where=where)))

    # 7. «매출»을 카드 매출로 (외식업 포스도 있음)
    if _SALES.search(said) and draft.metric_id.startswith("card") and "카드" not in said:
        notes.append(Note("info", msg.NOTE_SALES_CARD))

    # 8. «사람»을 방문인구로 (거주·근무인구도 있음)
    if draft.metric_id == "pop_visit" and _PEOPLE_ONLY.search(said) and not _PEOPLE_KIND.search(said):
        notes.append(Note("info", msg.NOTE_PEOPLE))
    return notes
