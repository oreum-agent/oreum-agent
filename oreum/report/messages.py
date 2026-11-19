"""화면에 보이는 한국어 문구. 문구는 이 파일에만 둡니다 (CONTRIBUTING.md 4장, 화면 설계).

통계 용어(p, z, 이중차분)는 화면 본문에 쓰지 않고 «자세히» 안에만 둡니다.
"""

import re

APP_TITLE = "오름"
APP_SUBTITLE = "제주 데이터 분석 도우미"  # 행사 효과만이 아니라 받기·분석·보고서를 대신 해 줌 (2026-11-15)
STEPS = ("① 묻기", "② 받기", "③ 받아 가기")
STEP_HINTS = ("궁금한 것을 적어요", "필요한 데이터를 준비해요", "결과를 보고 받아 가요")  # 단계마다 하는 일


def md(text: str) -> str:
    """화면(마크다운)에 낼 문장의 «~»를 글자 그대로 보이게 합니다.

    한 문장에 «~»가 두 번 있으면 그 사이가 취소선으로 바뀌기 때문입니다.
    """
    return str(text).replace("~", r"\~")


_SENTENCE_END = re.compile(r"(?<=[.?!])\s+(?=\S)")
LINE_BREAK = "  " + chr(10)  # 마크다운 줄바꿈 (줄 끝 공백 두 칸 + 줄바꿈)


def sentences(text: str) -> list[str]:
    """글을 문장으로 나눕니다 (숫자의 마침표·쉼표에서는 끊지 않음)."""
    return [part for part in _SENTENCE_END.split(str(text).strip()) if part]


def bullets(*texts: str, split: bool = True) -> str:
    """풀이 글을 한 줄에 한 가지씩 (마크다운 글머리표). 그림·타일 아래의 풀이가 한 문단으로 붙어 읽기
    힘들었음 (2026-11-17 사용자: 타일 풀이, 한계, 점 그림 풀이, 추이 그림 풀이가 모두 같은 꼴).

    split=True는 문장마다 한 줄. False는 받은 글 하나가 한 줄이고 그 안의 문장만 줄을 바꿉니다 (한계).
    """
    out = []
    for text in texts:
        parts = [s for line in str(text).split(LINE_BREAK) for s in sentences(line)]
        if split:
            out += [f"- {md(s)}" for s in parts]
        elif parts:
            out.append("- " + (LINE_BREAK + "  ").join(md(s) for s in parts))
    return chr(10).join(out)


FLAT_PCT = 0.05  # 소수 첫째 자리로 0.0%가 되는 증감률: 0.0% 늘었다고 하지 않고 거의 같았다고 말함


def way(pct: float) -> str:
    """증감률의 방향 말 (pct% way습니다 꼴의 틀에 넣음). 0.0%면 차이로 거의 같았다고 말합니다."""
    if abs(pct) < FLAT_PCT:
        return "차이로 거의 같았"
    return "늘었" if pct >= 0 else "줄었"


def signed(pct: float) -> str:
    """타일·표·한눈에 보기의 증감률. 전에는 변화가 없을 때도 더하기 부호가 붙어 나왔음 (2026-11-17 사용자)."""
    return "0.0% (거의 같음)" if abs(pct) < FLAT_PCT else f"{pct:+.1f}%"


def lines(text: str) -> str:
    """긴 안내를 문장마다 줄을 나눠 화면(마크다운)에 냅니다 («~»도 글자 그대로).

    «진행할 수 없습니다: 이유. 허브 사정. 할 수 있는 일…»이 한 덩어리로 붙어 읽기 힘들었음 (2026-11-10).
    """
    return LINE_BREAK.join(md(part) for part in _SENTENCE_END.split(str(text).strip()) if part)


def problem(body: str, title: str | None = None) -> str:
    """막힘·오류 상자 글: 굵은 제목 한 줄 + 문장마다 한 줄 (제목 기본은 «진행할 수 없어요»)."""
    return f"**{md(title or ERROR_TITLE)}**" + LINE_BREAK + lines(body)


_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+\-.!|~<>=:])")


def plain(text: str) -> str:
    """AI가 쓴 문장을 화면에 글자 그대로 내기 위한 처리 (2026-11-06 LLM 출구 막기).

    마크다운·HTML 기호를 모두 \\로 무력화해 링크·이미지(외부 주소 요청)·제목·표·HTML이 그려지지 않게
    합니다. 설명 카드, 되묻기 질문·선택지 버튼, Agent 기록처럼 AI가 쓴 글이 섞이는 곳에 씁니다.
    """
    return _MARKDOWN.sub(r"\\\1", str(text)).replace("\n", "  \n")


INTRO_TITLE = "오름은 이렇게 써요"
INTRO_STEPS = (
    ("① 묻기", "행사·사업과 날짜·지역을 적으면 분석 계획을 세워요. 계획은 확인하고 고칠 수 있어요."),
    ("② 받기", "허브 데이터는 함께 들어 있어요. 센터 데이터가 필요하면 받을 파일 목록을 알려 드려요."),
    ("③ 받아 가기", "판정과 그림·보고서를 만들고, 반출 전에 규정에 맞는지 먼저 점검해요."),
)
INTRO_NOTE = (
    "원본 데이터는 이 PC 밖으로 나가지 않아요. 판정은 공개된 규칙이 하고, AI는 계획과 설명 문장만 도와요."
)
INTRO_OK = "알겠어요"
HELP_BUTTON = "오름 사용법"
ABOUT_VERSION = "분석 엔진 버전 {app}, 규칙 버전 {rules} ({hash})"  # «오름 사용법» 창 맨 아래와 본문 바닥글
# 묻기·받기·결과 화면 본문 맨 아래에 버전과 함께 한 줄 (새 디자인에서 사라졌던 것을 되살림, 2026-11-16)
FOOTER_DATA_STAYS = "원본 데이터는 이 PC 밖으로 나가지 않아요."
UNDER_CONSTRUCTION = "화면을 만드는 중이에요."

# 위 띠
AI_ON = "AI 연결됨 ({name})"
AI_OFF = "AI에 연결되지 않아 입력 폼으로 진행해요."
AI_LOCKED = "AI 키가 잠겨 있어 입력 폼으로 진행해요. 담당자가 설정 «AI·허브 키»에서 풀 수 있어요."
AI_NO_KEY = "{key}가 없어 입력 폼으로 진행해요. {name} 모델을 쓰려면 설정 «AI·허브 키»에서 키를 넣어 주세요."
DATA_PERIOD = "내장 데이터 기간: {start} ~ {end}"
DATA_NONE = "내장 데이터 없음"
SYNTHETIC_ON = "가상 데이터로 미리 보는 중"
# «새 질문»·«이번 결과 지우기» 뒤에는 스위치를 끔: 켜진 채면 다음 결과를 진짜로 오해할 수 있음 (2026-11-16)
SYNTHETIC_TURNED_OFF = "«가상 데이터로 미리 보기»를 껐어요. 다시 보려면 사이드바 설정에서 켜 주세요."
# 이름에 «_가상»이 든 시험용 CSV를 실제로 읽은 결과. 전에는 이때도 «미리 보는 중»이라고 나와,
# CSV를 읽지 않은 것처럼(또는 센터 파일도 가상으로 뜨는 것처럼) 읽혔음 (2026-11-16)
SYNTHETIC_CSV = "가상 CSV 파일(이름에 «_가상»)을 읽어 분석한 결과예요. 값은 지어낸 것이에요."
SYNTHETIC_SKIPS_CSV = (
    "가상 미리 보기는 센터 CSV를 읽지 않고 가상 값으로 바로 분석해요. "
    "CSV 읽기까지 시험하려면 사이드바에서 끄고 가상 CSV 파일(이름에 «_가상»)이 든 폴더를 넣어 주세요."
)

# ① 묻기
ASK_PLACEHOLDER = "예) 2024년 11월 28일~12월 1일 대정읍 방어축제 뒤에 방문객이 정말 늘었나요?"
ASK_EXAMPLES = {
    "방어축제": "2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나",
    # 아래 둘은 내장 허브 데이터만으로 바로 결과까지 나옴 (2026-11-15 추가. 축제 날짜는 행사표에서 확인).
    # «애월 추석 연휴»는 사건 앞 기간이 내장 데이터보다 앞서 허브에서 더 받아야 해서 여기엔 넣지 않음
    "연동 외국인 관광객": "연동 외국인 관광객 2026년 7월~8월 추이",
    "성산읍 방문 현황": "성산읍 방문인구 2026년 상반기 추이",
    "애월 외식업 현황": "애월읍 외식업 매출 2025년 상반기 추이",
    # 2026 여름: 예년 중 2023년 여름(62일)만 허브에서 받으면 됨. 2024 여름은 세 해(186일)라 기본 한도를 넘음
    "제주 전체 캠페인": "2026 여름 도 전체 관광 캠페인 뒤 방문객",
}
ASK_MASK_NOTE = "질문 속 날짜·지역명이 아닌 숫자는 [수치]로 가린 뒤 AI에 보내요."
ASK_BUTTON = "계획 세우기"
ASK_BACK_TO_AI = "AI에게 다시 묻기"  # 폼에 와 있을 때(계획 고치기, AI 오류) AI로 돌아감
# 전에는 «활용 목적» 세 가지(논문·사업계획서 / 현황자료 / 영리)를 골랐는데, 앞의 둘은 무엇을 골라도
# 달라지는 것이 없었고 «사업계획서인데 영리»는 고를 수 없었음 (2026-11-16 사용자). 영리 여부만 체크로 받음
ASK_COMMERCIAL = "영리 목적으로 써요 (가게 홍보 등)"
ASK_COMMERCIAL_HELP = (
    "센터 데이터는 비영리로 쓰는 것이 조건이에요. 체크하면 계획 확인에서 제공기관과 협의가 필요하다고 "
    "알려 드려요. 분석 방법과 결과는 달라지지 않아요."
)
ASK_COMMERCIAL_AI = "영리 (가게 홍보 등)"  # AI 머리말 «활용 목적: …»에 넣는 말 (프롬프트가 이 말을 앎)
AGENT_LOG = "Agent 기록"
ASK_FORM_FALLBACK = "AI가 계획을 마치지 못해 입력 폼으로 이어가요. 판정 결과는 같아요."
# AI가 계획을 마치지 못한 까닭 (2026-11-11 설계 점검 B3: 전에는 키가 틀려도 인터넷이 막혀도 위 한 문장뿐).
# 코드는 oreum.plan.loop.FormReason. 오류 원문(영어)은 화면에 내지 않음
PLAN_FAIL = {
    "LLM_AUTH": "AI 키가 맞지 않아요. 설정 «AI·허브 키»에서 키를 다시 넣어 주세요.",
    "LLM_OFFLINE": "AI 서버에 연결하지 못했어요. 이 PC에서 인터넷이 막혀 있는지 확인해 주세요.",
    "LLM_RATE": "AI 사용 한도를 넘었거나 키의 잔액이 부족해요. 키를 발급한 계정을 확인해 주세요.",
    "LLM_MODEL": "이 키로는 고른 AI 모델을 쓸 수 없어요. 설정 «AI 모델»에서 다른 모델을 골라 주세요.",
    "LLM_ERROR": "AI 서버에서 오류가 났어요. 잠시 뒤 다시 해 주세요.",
    "LLM_REFUSAL": "AI가 이 질문에는 계획을 세우지 않았어요.",
    "LLM_MAX_TOKENS": "AI의 답이 길어 중간에 끊겼어요.",
    "LIMIT_TIME": "AI가 정해진 시간({seconds}초) 안에 계획을 마치지 못했어요.",
    "LIMIT_TOOLS": "AI가 정해진 횟수 안에 계획을 마치지 못했어요.",
    "LIMIT_REVISIONS": "AI가 정해진 횟수 안에 계획을 마치지 못했어요.",
    "LIMIT_ASKS": "되묻기가 정해진 횟수를 넘었어요.",
    "NO_SUBMIT": "AI가 계획을 내놓지 않았어요.",
}
ASK_FORM_FALLBACK_WHY = "{why} 입력 폼으로 이어가요. 판정 결과는 같아요."


def plan_fail_text(code: str | None, seconds: int) -> str:
    """AI가 계획을 마치지 못했을 때 화면에 낼 문장 (까닭 + 폼으로 이어감). 모르는 코드면 까닭 없는 문장."""
    why = PLAN_FAIL.get(code or "")
    return ASK_FORM_FALLBACK_WHY.format(why=why.format(seconds=seconds)) if why else ASK_FORM_FALLBACK


ASK_OTHER = "직접 입력"
ASK_OTHER_SEND = "보내기"  # 되묻기에 직접 적은 답을 보내는 단추
# 계획 확인 아래 한 줄 (전에는 app/views/ask.py에 글자로 박혀 있었음, 2026-11-16)
ASK_LOOP_STATS = "AI가 계획을 {revisions}번 고쳤고, 도구를 {tools}번 썼어요."
FORM_TITLE = "입력 폼"
FORM_METRIC = "무엇을 볼까요? (데이터와 지표)"
FORM_WHERE = "어느 지역인가요? (읍면동, 최대 4곳)"
FORM_TOO_MANY = "지역은 {max}곳까지 고를 수 있어요. 지금 {n}곳이에요. {over}곳을 빼 주세요."
FORM_ISLAND = "제주 전체"
FORM_WHEN = "**기간은?** 행사·사업 기간 (현황만 볼 때는 보고 싶은 기간)"
FORM_START = "시작일"
FORM_END = "종료일"
FORM_STAGGER_START = "{region} 시작일"
FORM_HOW = "어떤 분석인가요?"
FORM_HOW_OPTIONS = {
    "single": "한 지역의 행사·사업 효과 (예: 대정읍 방어축제)",
    "multi": "여러 지역에서 같은 기간에 한 사업의 효과 (예: 애월·한림 동시 캠페인)",
    "staggered": "여러 지역에서 시작일이 다른 사업의 효과 (예: 구좌 3월, 성산 4월 시작)",
    "status": "효과 판정 없이 추이·현황만 보기",
    "islandwide": "제주 전체 대상 사업 (예년 같은 기간과 비교)",
}
FORM_RAIN = "비 온 날을 빼고도 결과가 같은지 확인"
# 계획 확인 카드에도 같은 말로 (전에는 «최대 근거 강함»으로만 짐작할 수 있었음, 2026-11-10)
PLAN_RAIN = FORM_RAIN + ": {state}"
PLAN_RAIN_ON = "켬 (기상청 강수)"
PLAN_RAIN_OFF = "끔"
FORM_RAIN_HELP = "기상청 강수 자료로 비 온 날(1mm 이상)을 빼고 다시 계산해요. 하루 단위 데이터만 돼요."
FORM_COMMERCIAL = "가게 홍보 같은 영리 목적으로 씀"
FORM_SUBMIT = "계획 확인"

# 계획 확인
REVIEW_TITLE = "계획 확인"
# «거르기»는 «걸러 낸다(뺀다)»로 읽혀 «카페만 보기»가 «카페 빼기»로 오해됐음 (2026-11-07 제보) → «좁히기»
# «좁히기»·«좁힐 칸»도 무엇을 하는 것인지 바로 읽히지 않음 (2026-11-16 사용자) → 결과 줄 «…만 봅니다»에 맞춰
# «일부만 보기»·«조건»
FILTER_TITLE = "업종 등 일부만 보기 (센터 데이터)"
FILTER_NOTE = (
    "기준을 고르고 포함할 말을 적으면 그 말이 든 행(업종·가게)만 남겨서 세어요. 나머지는 빼고 세어요. "
    "파일 내용은 화면에 나오지 않아요."
)
FILTER_COLUMN = "고를 기준"
FILTER_WORD = "포함할 말"
FILTER_WORD_HINT = "예) {word}"
# 칸마다 어떤 말이 들어 있는지 예시 (명세서 «(참고표1) 업종코드표»의 이름, 파일 값이 아님).
# 전에는 기본 칸이 소분류인데 예시는 중분류 이름 «한식»이라, 그대로 넣으면 «한식부페»·«일반한식/백반»만
# 남고 냉면집·해장국 같은 한식 16개가 빠졌음 (2026-11-16)
FILTER_EXAMPLES = {"biz_mid_nm": ["한식", "분식"], "biz_small_nm": ["냉면집", "커피전문점"]}
FILTER_COLUMN_EX = "{col} (예: {words})"
FILTER_ADD = "이 조건 넣기"
FILTER_CLEAR = "조건 모두 빼기 (전체 보기)"
FILTER_ON = "**«{word}»만 봐요**: {col}에 «{word}» 글자가 든 행만 세어요"
FILTER_BY_AI = (
    "AI가 질문 속 말을 보고 넣은 조건이에요. 전체를 보려면 아래 «업종 등 일부만 보기»에서 "
    "«조건 모두 빼기»를 누르세요."
)
KIND_SHORT = {
    "single": "한 곳 효과 판정",
    "multi": "여러 곳 동시 효과 판정",
    "staggered": "차례로 시작한 사업 효과 판정",
    "status": "현황",
    "islandwide": "제주 전체 이례성",
}
REVISIT_PREVIEW = "{kind}, {data}, {start}부터 {length}{unit}"
KIND_TEXT = {
    "single": "한 곳에서 사건 뒤에 비교 지역보다 더 달라졌는지 봐요 (효과 판정)",
    "multi": "여러 곳을 묶어 사건 뒤에 비교 지역보다 더 달라졌는지 봐요 (효과 판정)",
    "staggered": "지역마다 시작한 때가 달라, 시작한 순서대로 비교해요 (효과 판정)",
    "status": "추이와 전년 대비, 다른 읍면동과 비교한 순위를 봐요 (현황)",
    "islandwide": "제주 전체가 예년 같은 기간과 얼마나 달랐는지 봐요. 원인은 말하지 않아요 (이례성)",
}
# 보고서 문서의 «방법» 줄 (합니다체). 화면의 KIND_TEXT와 같은 내용
KIND_TEXT_DOC = {
    "single": "한 곳에서 사건 뒤에 비교 지역보다 더 달라졌는지 봅니다 (효과 판정)",
    "multi": "여러 곳을 묶어 사건 뒤에 비교 지역보다 더 달라졌는지 봅니다 (효과 판정)",
    "staggered": "지역마다 시작한 때가 달라, 시작한 순서대로 비교합니다 (효과 판정)",
    "status": "추이와 전년 대비, 다른 읍면동과 비교한 순위를 봅니다 (현황)",
    "islandwide": "제주 전체가 예년 같은 기간과 얼마나 달랐는지 봅니다. 원인은 말하지 않습니다 (이례성)",
}
CAP_TEXT = {
    "strong": "최대 «근거 강함»까지 나올 수 있어요",
    "weak": "최대 «근거 약함»까지 나올 수 있어요",
    "undecidable": "이 계획으로는 판단할 수 없어요",
    "status_only": "현황(과 이례성)만 볼 수 있어요",
}
DATA_READY = "필요한 데이터: 내장 허브 데이터 (바로 분석)"
# 내장 기간 밖 날을 허브에서 더 받아야 할 때 («바로 분석»이라고 잘못 나왔음, 2026-11-10 패키지 점검 ⑤)
DATA_HUB_FETCH = "필요한 데이터: 내장 허브 데이터 + 허브에서 더 받기 (약 {n:,}회 호출)"
DATA_CENTER = "필요한 데이터: 센터에서 CSV {n}개를 받아야 해요"
CAP_LABEL = "나올 수 있는 결과: {cap}"
REVIEW_GO = "이 계획으로 진행"
REVIEW_AGAIN = "계획 고치기"
# AI가 묻지 않고 정한 것 (oreum/plan/notes.py, 2026-11-08). 낱말로 찾아 잘못 걸릴 수 있어 «정했어요» 말투
NOTE_TITLE = "질문에 없거나 달라서 AI가 정한 것이에요. 맞는지 확인해 주세요."
NOTE_INFO_HEAD = "참고로 AI가 이렇게 봐요."
NOTE_BIZ_HUB = "이 데이터는 업종으로 나눌 수 없어서, {words}만이 아니라 {where} 전체의 {metric} 봅니다."
NOTE_BIZ_CENTER = (
    "{words_ro} 좁히지 않아서 {where} 전체 업종의 {metric} 봅니다. «업종 등 일부만 보기»에서 넣을 수 있어요."
)
NOTE_BIZ_PARTIAL = (
    "{words_ro} 따로 좁히지 않았어요. 지금은 {where}의 {kept}만 봅니다. "
    "«업종 등 일부만 보기»에서 바꿀 수 있어요."
)
NOTE_FROM = (
    "끝나는 날을 말씀하지 않으셔서 사건 기간을 이렇게 잡았어요: {span}. "
    "그 뒤에도 계속했다면 «계획 고치기»에서 끝난 날로 바꾸세요."
)
NOTE_DATE_MISMATCH = "말씀하신 날짜({said})가 계획 날짜와 달라요. 아래 날짜가 맞는지 꼭 확인해 주세요."
NOTE_YEAR_EARLIER = (
    "말씀하신 {said}년보다 앞선 {first}년부터 기간을 잡았어요. 전년 대비는 오름이 따로 계산하니, "
    "보는 기간에는 물어보신 해만 넣는 것이 맞는지 확인해 주세요."
)
NOTE_REGION_GUESS = "{names} 질문에 없던 지역이에요. AI가 정했으니 맞는지 확인해 주세요."
NOTE_EVENT_TABLE = "{name} 날짜가 행사표({dates})와 달라요. 계획은 {span}이에요. 맞는지 확인해 주세요."
NOTE_DAYS_GUESS = "행사 날짜({span})는 말씀하신 것이 아니라 AI가 정했어요. 맞는지 확인해 주세요."
NOTE_WEEK_MISMATCH = (
    "말씀하신 «{week}»는 보통 {cands}예요. 그런데 계획 날짜({span})는 그 주가 아니에요. 날짜를 확인해 주세요."
)
NOTE_WEEK_READ = "«{week}»를 이렇게 봤어요: {span}. 주를 세는 법에 따라 하루이틀 어긋날 수 있어요."
NOTE_FOREIGN = "이 데이터는 내국인만 셉니다. 외국인 방문객은 들어 있지 않아요."
NOTE_EFFECT_ONLY = (
    "무엇이 달라졌는지 말씀하지 않으셔서 방문인구(다녀간 사람 수)로 봅니다. "
    "매출을 보려면 «계획 고치기»에서 바꾸세요."
)
NOTE_NO_PERIOD = (
    "기간을 말씀하지 않으셔서 이렇게 잡았어요: {start} ~ {end}. 다른 기간은 «계획 고치기»에서 바꾸세요."
)
NOTE_SEASON = "{word} {months}로 봅니다."
NOTE_PLACE = "«{place}»만 따로 볼 수는 없어서 {where} 전체로 봅니다."
NOTE_SALES_CARD = "«매출»을 카드 매출로 봅니다. 식당·카페 매출만 보려면 외식업 포스 데이터로 바꿀 수 있어요."
NOTE_PEOPLE = (
    "사람 수를 방문인구(다녀간 사람)로 봅니다. 사는 사람·일하는 사람은 거주·근무인구로 바꿀 수 있어요."
)
# 기간을 말하지 않은 현황 계획이 자료 끝을 넘어, 코드가 자료가 있는 최근 기간으로 당김 (2026-11-16)
NOTE_PERIOD_RECENT = (
    "기간을 말씀하지 않아 자료가 있는 최근 {length}({start} ~ {end})로 봤어요. "
    "다른 기간은 «계획 고치기»에서 바꾸세요."
)
# 되묻기에서 지역·행사가 처음 질문과 다른 것으로 바뀐 계획 (2026-11-16: «들불축제» 질문이 방어축제 계획이
# 됐는데 보고서 제목과 AI 설명은 들불축제였음). 질문 글에 답을 붙여 두고(oreum.plan.notes.split_changed),
# 계획 메모와 보고서가 알립니다
QUESTION_CHANGED = "{first} (되묻기에서 바꿈: {answer})"
NOTE_CHANGED = "처음 질문과 다른 것을 분석해요: {what}. 맞는지 확인해 주세요."
REPORT_TARGET_DOC = "실제로 분석한 대상: {target}"
REVIEW_GO_RUN = "이 계획으로 분석"
REVIEW_BLOCKED = "고쳐야 할 문제가 있어 진행할 수 없어요."

# ② 받기
GET_TITLE = "데이터 받기"
GET_HUB_OK = "내장 허브 데이터로 분석해요 ({start} ~ {end})"
GET_HUB_FETCH = (
    "내장 허브 데이터({start} ~ {end})에 없는 날은 분석할 때 허브에서 받아요 (약 {n:,}회 호출, "
    "«인터넷으로 허브 데이터 보충»이 켜져 있어야 함)"
)
GET_CENTER_FILES = "센터 시스템에서 받을 파일은 {n}개예요. 받은 CSV를 한 폴더에 모아 경로를 넣어 주세요."
GET_CENTER_HOW = (
    "1. 이 PC의 **데이터 조회 시스템**에서 아래 조회표대로 CSV를 내려받아요. "
    "한 번에 한 달씩, 읍면동·업종 칸은 고르지 말고 전체로 받아요.\n"
    "2. 받은 CSV를 한 폴더에 모아요. 파일 이름은 바꾸지 않아도 돼요.\n"
    "3. 그 폴더 경로를 아래에 넣고 «폴더 확인»을 누르거나, CSV 파일을 아래 칸에 끌어다 놓아요."
)
GET_CENTER_NOTE = (
    "오름은 센터 시스템을 직접 조회하지 않아요. 받을 파일이 많으면 «조회표 저장»으로 저장해 "
    "센터 운영자에게 미리 받아 달라고 요청할 수 있어요. "
    "업종 고르기는 오름이 하고, 원본 CSV는 이 PC 밖으로 나가지 않아요."
)
# 센터 CSV가 없는 사람(센터 밖에서 켜 본 사람)은 받기 화면에서 멈췄음 (2026-11-14 화면 점검)
GET_CENTER_NO_FILES = (
    "센터 CSV가 아직 없다면, 왼쪽 설정의 «가상 데이터로 미리 보기»를 켜서 "
    "지어낸 데이터로 결과 화면까지 먼저 볼 수 있어요."
)
GET_FOLDER_HELP = (
    "경로 찾기: 파일 탐색기에서 CSV 폴더를 연 뒤 위쪽 주소창을 누르면 경로가 글자로 바뀌어요. "
    "그대로 복사(Ctrl+C)해 여기에 붙여 넣으세요(Ctrl+V)."
)
GET_TABLE_TITLE = "조회표: 받을 CSV {n}개 (받음 {done}개)"
GET_TABLE_SAVE = "조회표 저장 (CSV)"
GET_NEED_FILES = "센터 CSV 폴더를 넣고 «폴더 확인»을 누르면 분석할 수 있어요."
GET_FOLDER = "센터 CSV 폴더"
GET_FOLDER_HINT = r"예) C:\Users\사용자\Downloads\오름"
GET_FOLDER_CHECK = "폴더 확인"
GET_UPLOAD = "또는 CSV 파일을 여기에 끌어다 놓기"
GET_UPLOAD_HELP = "여러 파일을 한 번에 넣을 수 있어요. 파일은 이 PC 안에서만 읽고, 따로 복사해 두지 않아요."
GET_UPLOAD_CLEAR = "올린 파일 {n}개 모두 지우기"  # 하나씩 ×를 누르지 않게 (2026-11-18 사용자)
GET_SKIPPED = {  # 읽어 볼 수조차 없는 파일 (docs/센터_CSV_시험.md A1·A3)
    "EMPTY_FILE": "{name}: 빈 파일이라 뺐어요. 센터에서 다시 받아 주세요.",
    "UNREADABLE": "{name}: CSV로 읽을 수 없는 파일이라 뺐어요 (엑셀 파일이면 CSV로 저장해 넣어 주세요).",
    "NO_HEADER": "{name}: 첫 줄(칼럼 이름)이 없어 뺐어요.",
}
GET_FILE_EMPTY = "{name}: 칼럼 이름만 있고 행이 없어요. 그달은 빠진 달로 세어요."
GET_DUP_FILE = "{name}: 내용이 똑같은 파일이 또 있어 하나만 써요."
GET_OVERLAP = "{name}: 같은 달이 든 다른 파일과 내용이 달라 분석할 수 없어요. 둘 중 하나만 남겨 주세요."
GET_FOLDER_MISSING = "폴더를 찾을 수 없어요. 경로를 다시 확인해 주세요."
GET_TABLE_ROW = "{name}: {total}개월 중 {done}개월 확인"
GET_MONTH_MAYBE = (
    "{month} 파일을 찾지 못했어요. 아래 «알아보지 못한 파일»이 그 달일 수 있으니 먼저 연결해 보세요."
)
GET_MONTH_MISSING = "{month} 파일이 없어요. 같은 조건으로 받아 폴더에 넣고 «폴더 확인»을 다시 눌러 주세요."
GET_NO_FILES = "이 데이터의 파일을 찾지 못했어요."
GET_NO_MONTHS = "계획에 필요한 달의 파일이 하나도 없어요. 위에 적힌 달의 파일을 넣고 다시 확인해 주세요."
NO_PERIOD_DATA = (
    "받은 데이터에 보는 기간({start} ~ {end})의 자료가 없습니다. "
    "이 기간의 파일을 넣고 다시 확인하거나, 계획의 기간을 바꿔 주세요."
)
GET_UNKNOWN_FILE = "어떤 데이터인지 알아보지 못한 파일: {name}"
GET_UNKNOWN_GONE = (
    "{name} 파일을 열 수 없어요. 폴더 확인 뒤에 파일을 옮기거나 지운 것 같아요. "
    "«폴더 확인»을 다시 눌러 주세요."
)
GET_ENCODING_GUESSED = "일부 파일은 인코딩을 추측해서 읽었어요 (cp949)."
GET_SCHEMA_CHANGED = (
    "{name}에 명세에 없는 칼럼이 있어요. 센터 데이터가 갱신되었을 수 있어요 (분석은 진행할 수 있어요)."
)
GET_MAP_TITLE = "이 파일은 어떤 데이터인가요?"
GET_MAP_DATASET = "데이터"
GET_MAP_COLUMN = "«{col}»에 해당하는 칼럼"
GET_MAP_NOTE = "칼럼 이름만 보여 드려요. 파일 내용은 화면에 나오지 않아요."
GET_MAP_GO = "이 칼럼으로 연결"
GET_MAP_DONE = "연결했어요: {name}"
GET_RUN_PARTIAL = "받은 기간만으로 분석"
GET_RUN = "분석 실행"
GET_STEPS = (
    "분석은 데이터 합치기 → 비교 지역 고르기 → 가짜 사건 계산 → 검사 순서로 돌아요. "
    "반출 점검과 보고서는 결과 화면의 «보고서 만들기»에서 해요."
)

# ③ 받아 가기
VERDICT_BADGE = {
    "strong": ("●●●", "달라졌다고 볼 근거가 강해요"),
    "weak": ("●●○", "달라졌을 수 있지만 근거가 약해요"),
    "none": ("●○○", "평소와 다르다고 볼 근거가 없어요"),
    "undecidable": ("○○○", "이 데이터로는 판단할 수 없어요"),
}
TILE_EFFECT = "비교 지역보다 더 달라진 폭"
# 판정 카드의 결론 문장 (배지와 같은 말을 되풀이하던 «달라졌다고 볼 근거가 강합니다» 대신, 2026-11-06)
VERDICT_HEADLINE = "사건 기간에 비교 지역보다 {pct:.1f}% {way}어요."
VERDICT_HEADLINE_NONE = "사건 기간에 비교 지역보다 {pct:.1f}% {way}지만, 평소에도 이만큼은 흔들려요."
# 보고서 문서의 «한눈에 보기» 결과 줄 (합니다체). 화면과 같은 규칙 문장
VERDICT_HEADLINE_DOC = "사건 기간에 비교 지역보다 {pct:.1f}% {way}습니다."
VERDICT_HEADLINE_NONE_DOC = "사건 기간에 비교 지역보다 {pct:.1f}% {way}지만, 평소에도 이만큼은 흔들립니다."
TILE_REGIONS_MORE = "{first} 외 {more}곳"
# 타일 아래에 늘 보이는 풀이 (물음표 풍선에만 있던 설명으로는 숫자가 무엇인지 알 수 없었음, 2026-11-13)
TILE_EFFECT_NOTE = "사건 직전을 평소로 놓고, 비교 지역보다 얼마나 더 달라졌는지 잰 값이에요 (지표: {metric})."
TILE_CHANCE_NOTE = "약 {pct}%. 사건이 없었어도 우연히 이만큼 벌어질 가능성이에요."
TILE_REGIONS_NOTE = "사건 전에 대상 지역과 가장 비슷하게 움직인 {n}곳이에요: {names}"
TILE_CHANCE = "우연일 가능성"
TILE_CHANCE_VALUE = "{n}번 중 {k}번꼴"
TILE_REGIONS = "비교한 지역"
ROUTE_TEXT = {
    "spatial": "다른 지역과 비교",
    "multi": "다른 지역 묶음과 비교",
    "temporal": "같은 지역의 과거와 비교",
    "staggered": "시작 순서대로 비교",
}
# «믿어도 되나?» 카드의 문장 (예전 «항목 — 값» 꼴 대신, 2026-11-06 디자인 점검)
CHECK_LINE_PRETREND = {
    "ok": "사건 전 흐름이 비교 지역과 비슷했어요.",
    "border": "사건 전 흐름이 비교 지역과 조금 달라 판정을 한 단계 낮췄어요.",
    "fail": "사건 전 흐름이 비교 지역과 달라 사건의 효과인지 판단할 수 없어요.",
}
CHECK_LINE_RAIN_DONE = "비 온 날 {days}일을 빼고 다시 계산하면 {effect:+.1f}%예요."
CHECK_LINE_RAIN_SAME = " 크기는 달라도 방향이 같아 판정은 그대로예요."
CHECK_LINE_RAIN = {
    "missing": "강수 자료가 없어 비 온 날을 빼고 다시 계산하지 못했어요.",
    "not_applicable": "월 단위 자료라 비 온 날을 빼는 계산은 하지 않았어요.",
    "no_rain_days": "사건 기간에 비가 오지 않아 비 온 날을 뺄 필요가 없었어요.",
    "all_rain_days": "사건 기간 내내 비가 와 비 온 날을 빼고 계산할 수 없었어요.",
}
# 보고서 문서의 «방법» 줄 (문서는 합니다체). 화면은 아래 CHECK_LINE_ROUTE
CHECK_LINE_ROUTE_DOC = {
    "spatial": "비교는 다른 지역들과 했습니다.",
    "multi": "비교는 다른 지역 묶음과 했습니다.",
    "temporal": "비교 지역이 모자라 같은 지역의 과거와 비교했습니다.",
    "staggered": "지역마다 시작한 순서대로 비교했습니다.",
}
CHECK_LINE_ROUTE = {
    "spatial": "비교는 다른 지역들과 했어요.",
    "multi": "비교는 다른 지역 묶음과 했어요.",
    "temporal": "비교 지역이 모자라 같은 지역의 과거와 비교했어요.",
    "staggered": "지역마다 시작한 순서대로 비교했어요.",
}
# «믿어도 되나?» 줄머리 (전에는 «✓ 문장»·«· 문장»이 한 덩어리 글이라 항목이 나뉘어 보이지 않았음, 2026-11-13)
# 목록을 두 묶음으로: 검사한 것과, 검사가 아닌 참고 (2026-11-13)
CHECK_GROUP_TESTS = "검사 결과 (✓ 통과, ⚠ 주의할 점)"
CHECK_GROUP_NOTES = "참고 (검사는 아니고 알아 둘 내용)"
CHECK_TITLE = {
    "pretrend": "사건 전 흐름",
    "rain": "비 온 날",
    "route": "비교 방식",
    "downgrade": "판정 낮춤",
    "limit": "알아 둘 점",
}
RAIN_TEXT = {
    "done": "했음",
    "missing": "강수 자료 없음",
    "not_applicable": "해당 없음 (월 단위)",
    "no_rain_days": "사건 기간에 비 없음",
    "all_rain_days": "사건 기간 내내 비",
}
DETAIL = "자세히"
STATUS_TITLE = "현황"
# 전년 대비가 없는 까닭 (화면은 해요체, 보고서 «한계»는 _DOC의 합니다체). oreum.pipeline.no_yoy_reason이 고름
STATUS_NO_YOY = "내장 데이터에 전년 같은 기간이 없어 전년 대비 증감률은 내지 않았어요."
STATUS_NO_YOY_DOC = "내장 데이터에 전년 같은 기간이 없어 전년 대비 증감률은 내지 않았습니다."
# 기간 전체로는 못 내고, 두 해 모두 자료가 있는 달끼리만 비교함 (StatusResult.partial_growth, 2026-11-17)
STATUS_NO_YOY_PARTIAL = (
    "올해나 전년에 자료가 없는 달이 있어 기간 전체의 전년 대비는 내지 않고, "
    "두 해 모두 자료가 있는 달끼리만 비교했어요."
)
STATUS_NO_YOY_PARTIAL_DOC = (
    "올해나 전년에 자료가 없는 달이 있어 기간 전체의 전년 대비는 내지 않고, "
    "두 해 모두 자료가 있는 달끼리만 비교했습니다."
)
STATUS_GROWTH_PARTIAL = "전년 같은 달 대비 ({n}개 달만)"
FACT_GROWTH_PARTIAL_DOC = (
    "보는 기간 {of}개 달 가운데 두 해 모두 자료가 있는 {n}개 달만 비교하면, "
    "전년 같은 달보다 {pct:.1f}% {way}습니다."
)
GLANCE_STATUS_PARTIAL = "전년 같은 달 대비 {pct} ({n}개 달만 비교)"  # pct는 signed()
REGION_TEXT_PARTIAL = " 자료가 있는 {n}개 달만 비교하면 전년 같은 달보다 {pct:.1f}% {way}습니다."
FACT_GROWTH_PARTIAL_CELL = "{pct} ({n}개 달)"
# 효과 판정은 사건 앞 비교 기간부터 사건이 든 달까지만 읽음. 전년 대비는 그 조회 기간 전체로 내는데 그 전년은
# 읽지 않아 늘 없음. 전에는 이때도 «내장 데이터에 전년 같은 기간이 없어»라고 해, 내장 데이터에 전년 같은 달이
# 있는 사건(2025-10 등)에서 사실과 달랐음 (2026-11-16)
STATUS_NO_YOY_EFFECT = (
    "효과 판정은 사건 앞 비교 기간까지 포함한 조회 기간({start} ~ {end})의 자료만 읽어요. "
    "전년 대비는 이 기간 전체로 내는데, 그 전년 자료는 읽지 않아 전년 대비 증감률은 내지 않았어요."
)
STATUS_NO_YOY_EFFECT_DOC = (
    "효과 판정은 사건 앞 비교 기간까지 포함한 조회 기간({start} ~ {end})의 자료만 읽습니다. "
    "전년 대비는 이 기간 전체로 내는데, 그 전년 자료는 읽지 않아 전년 대비 증감률은 내지 않았습니다."
)
FIGURES_TITLE = "만든 그림 보기"
LIMITS_TITLE = "한계"
BUNDLE_TOGGLE = "내보낼 묶음"
BUNDLE_OPTIONS = {"A": "A 상대 (지수·증감률)", "B": "B 수준 (값 그림)"}
BUNDLE_NOTE = "둘을 함께 내보내면 원래 값이 복원되어 하나만 골라요."
GATE_PASSED = "사전 점검을 통과했어요. 반출 승인은 센터가 해요."
GATE_BLOCKED = "반출 점검에 걸려 파일을 만들지 않았어요"
FILES_SAVED = "저장한 곳: {path}"
REVISIT_TITLE = "재방문 코드"
REVISIT_NOTE = (
    "다음에 이 코드를 넣으면 같은 계획이 다시 나와요. 만든 보고서(Word·PDF)에도 같은 코드가 적혀 있어요."
)
REVISIT_FILTERS = (
    "재방문 코드에는 «일부만 보기» 조건이 담기지 않아요. 다시 올 때 계획 확인 화면에서 넣어 주세요: {items}"
)
NEW_QUESTION = "새 질문"
MAKE_REPORT = "보고서 만들기"
# 사용 AI 명시 (NFR-18): 화면 설명 카드 아래와 보고서 끝에 같은 문장
EXPLAIN_BY_AI = "설명 문장을 쓴 AI: {model} (문장 속 숫자는 분석 결과와 대조했습니다)"
EXPLAIN_BY_TEMPLATE = "설명 문장: 정해진 문장 틀로 썼습니다 (AI를 쓰지 않음)"
# AI를 불렀지만 그 문장을 쓰지 못한 때의 까닭 (코드는 oreum.llm.explain의 reason)
EXPLAIN_BY_TEMPLATE_WHY = "설명 문장: 정해진 문장 틀로 썼습니다 ({why})"
EXPLAIN_FAIL = {
    "LLM_AUTH": "AI 키가 맞지 않아 AI를 쓰지 못함",
    "LLM_OFFLINE": "AI 서버에 연결하지 못함",
    "LLM_RATE": "AI 사용 한도를 넘었거나 키의 잔액이 부족함",
    "LLM_MODEL": "이 키로는 고른 AI 모델을 쓸 수 없음",
    "LLM_ERROR": "AI 서버 오류",
    "LLM_REFUSAL": "AI가 설명을 쓰지 않음",
    "LLM_CHECK_FAILED": "AI가 쓴 문장이 숫자 대조를 통과하지 못해 쓰지 않음",
    "LLM_WHITELIST": "AI에 보낼 수 없는 값이 있어 보내지 않음",
}
JUDGE_NO_AI = (
    "판정 숫자와 등급은 정해진 통계 규칙(rules.yaml)으로 계산했고, AI는 이 계산에 관여하지 않습니다."
)
ADD_LEVEL_FIGURE = "수준 그림도 넣기 (시연용: 묶음 A에 넣으면 반출 점검에 걸려요)"

# 사이드바·설정
SIDEBAR_REVISIT = "재방문 코드 입력"
SIDEBAR_REVISIT_GO = "불러오기"
SETTING_MODEL_NO_KEY = " (키 없음)"
SETTING_MODEL_HAS_KEY = " (키 있음)"
SETTING_MODEL_LOCKED = " (키 잠김)"
SETTINGS = "설정"
SETTING_NETWORK = "인터넷으로 허브 데이터 보충"
SETTING_NETWORK_HELP = (
    "내장 데이터 밖 날짜를 제주데이터허브에서 받아요 (허브 키·하루 한도 필요). 끄면 내장 데이터만 써요."
)
SETTING_AI_KEY = "AI 키"
SETTING_AI_KEYS = {"anthropic": "Anthropic(Claude) 키", "openai": "OpenAI 키"}
SETTING_HUB_KEY = "제주데이터허브 키 (허브 보충용)"
SETTING_KEYS = "AI·허브 키"
SETTING_HUB_QUOTA = "허브 하루 호출 한도 (유동인구)"
SETTING_HUB_QUOTA_HELP = (
    "제주데이터허브에서 이 PC의 허브 키가 받은 하루 호출 한도예요. 기본은 1,000회이고, 증량이 승인되면 "
    "승인된 숫자로 바꿔 주세요. 오름은 이 한도의 95%까지만 쓰고, 계획 확인의 «하루에 다 받을 수 없습니다» "
    "안내도 이 숫자를 따라요."
)
SETTING_HUB_QUOTA_DONE = "허브 하루 호출 한도를 {n:,}회로 저장했어요."

# 허브 보충 안내 (분석 화면). 403·429 숫자 대신 쉬운 말과 할 수 있는 일 (2026-11-10)
HUB_REFUSED = (
    "제주데이터허브가 오늘 호출을 받아 주지 않았습니다. 보통 이 키의 오늘 호출 한도({quota:,}회)를 다 쓴 "
    "경우라, 내일 다시 하면 받을 수 있습니다. 지금은 내장 데이터 기간({have}) 안으로 날짜를 옮기거나, "
    "센터 PC라면 같은 지표의 센터 CSV로 분석할 수 있습니다. 이 키로 처음 받는 것이라면 제주데이터허브에서 "
    "이 데이터를 키의 프로젝트에 담았는지도 확인해 주세요."
)
# 하루 한도보다 많이 받아야 할 때: «내일 다시» 해도 안 됨 (2026-11-10 패키지 점검 ⑥)
HUB_OVER_DAILY = (
    "허브에서 더 받으려면 {need:,}회를 불러야 하는데, 하루 한도로 받을 수 있는 양({stop:,}회)보다 "
    "많아 하루에 다 받을 수 없습니다. 기간을 줄이거나, 센터 PC라면 같은 지표의 센터 CSV로 분석해 주세요. "
    f"허브 한도가 늘었다면 설정 «{SETTING_HUB_QUOTA}»에 적은 뒤 다시 하면 됩니다."
)
HUB_LEFT_SHORT = (
    "허브에서 더 받으려면 {need:,}회를 불러야 하는데, 오늘 남은 한도는 {left:,}회입니다. 내일 다시 하거나, "
    "기간을 줄이거나, 내장 데이터 기간({have}) 안으로 날짜를 옮겨 주세요."
)
HUB_ERROR = "제주데이터허브에서 받다가 멈췄습니다 ({why}). 잠시 뒤 다시 해 보세요."
# 기간 안에 자료가 없는 날 (2026-11-10): 전에는 말없이 빼서, 하루가 빠진 줄도 몰랐음
DAYS_BLANK_CELL = (
    "허브가 보낸 그날 표 자체에 문제가 있는 날(날짜·지역 이름·칸 수 등)은 "
    "모든 지역에서 그날을 빼고 계산합니다. 뺀 날: {days}"
)
EMD_BLANK_CELL = (
    "{emd}: 허브가 보낸 표에서 이 지역의 칸이 빠진 날은 이 지역만 그날을 빼고 계산합니다. "
    "0으로 채우면 실제보다 적게 잡혀 채우지 않습니다. 뺀 날: {days}"
)
EMD_COMPARE_BLANK = (
    "비교 지역 {emd}: 허브 표에서 칸이 빠진 날은 비교 평균에서 이 지역만 빼고 계산합니다. 뺀 날: {days}"
)
EMD_ISLAND_OUT = (
    "제주 전체에서 뺀 지역: {emds}. 이 기간에 허브 표에서 칸이 빠진 날이 있어, 올해와 예년 모두에서 빼고 "
    "나머지 {n}곳으로 비교합니다."
)
# 제주 전체인데 자료에 없는 지역 (제주시만 있는 데이터 등): 무엇의 합계인지 밝힘 (2026-11-16)
ISLAND_ABSENT = (
    "이 데이터에는 {n}곳({emds})의 자료가 없어, 제주 전체가 아니라 자료가 있는 {m}곳의 합계로 봤습니다."
)
RANK_OUT = "순위는 빈 날이 없는 {n}곳 중에서 매겼습니다 (빈 날이 있어 뺀 지역: {emds})."
DAYS_NO_DATA = "허브에 자료가 없는 날은 빼고 계산합니다. 뺀 날: {days}"
# 허브가 통째로 내주지 않는 구간 (중국인 방문인구 2025-04-01~05-31, 2026-11-16). 날짜를 하나씩 늘어놓지 않음
DAYS_HUB_HOLE = "허브가 {start} ~ {end}({n}일)의 자료를 내주지 않아, 그 기간은 빼고 계산합니다."
DAYS_IN_EVENT = (
    "사건 기간 안에서도 빠진 날이 있어, 그날을 뺀 나머지 날로 효과를 계산합니다. 사건 기간에서 뺀 날: {days}"
)
# 효과만 못 내고 현황은 나올 때의 제목 (2026-11-10): «진행할 수 없습니다»는 결과가 아예 없다는 말로 읽힘
EFFECT_FAIL_TITLE = "효과는 판정할 수 없어요"
# 서버를 켜 둔 채 다음 사람에게 넘길 때 (2026-11-11 여러 이용자 대책). 키는 담당자 것이라 건드리지 않음
END_USE = "이용 마치기"
END_USE_NOTE = (
    "다음 사람에게 PC를 넘기기 전에 눌러요. 이 화면의 질문, 계획, 결과, 올린 파일, "
    "«만든 보고서» 목록을 비워요."
)
END_USE_RUNS = (
    "이 화면에서 만든 보고서 {n}건이 runs 폴더에 있어요. 남기면 다음 사람이 첫 화면에서 안내를 봐요."
)
END_USE_DELETE = "반출 신청을 마쳤고, 내가 만든 보고서를 지워도 돼요"
END_USE_GO = "이용 마치기"
END_USE_DONE = "이용을 마쳤어요. 화면을 비웠어요."
END_USE_DONE_RUNS = "이용을 마쳤어요. 화면을 비우고 내가 만든 보고서 {n}건(파일 {files}개)을 지웠어요."
CLEAR_RUNS = "기록 지우기"
CLEAR_RUNS_CONFIRM = "실행 결과 폴더(runs)를 모두 지워요. 반출 승인을 받지 않은 파일도 함께 지워져요."
CLEAR_RUNS_GO = "지우기"
CLEAR_RUNS_OK = "결과 폴더를 모두 지워도 돼요"
CLEAR_RUNS_DONE = "파일 {n}개를 지웠어요."
SETTING_AI_KEY_SAVED = "저장된 키: {masked}"
SETTING_AI_KEY_SAVE = "키 저장"
SETTING_AI_KEY_DONE = "키를 암호화해 이 PC의 오름 폴더에 저장했어요. 화면에는 앞 4자리만 보여요."
SETTING_AI_KEY_LOCKED = "저장됨 (잠김)"
# 담당자 암호로 키를 잠금 (2026-11-16): 전에는 .env에 글자 그대로 있어 파일을 열면 키가 보였음
LOCK_SET_NOTE = (
    "키는 담당자 암호로 암호화해 저장해요. 암호를 모르면 이 PC의 파일을 열어도 키를 볼 수 없어요. "
    "먼저 담당자 암호를 정해 주세요."
)
LOCK_SET_PLAIN = "암호 없이 저장된 키가 {n}개 있어요. 암호를 정하면 그 키를 암호화해 옮겨요."
LOCK_PW_NEW = "새 암호 (8자 이상)"
LOCK_PW_AGAIN = "새 암호 한 번 더"
LOCK_SET_GO = "암호 정하기"
LOCK_SET_DONE = "암호를 정했어요. 이제 키는 암호화되어 저장돼요."
LOCK_PW = "담당자 암호"
LOCK_LOCKED = "키가 잠겨 있어요. 담당자 암호를 넣고 «잠금 풀기»를 누르면 AI와 허브 보충을 쓸 수 있어요."
LOCK_OPEN = (
    "키가 풀려 있어요 (오름을 끌 때까지). 키를 넣거나 바꾸거나 지우려면 담당자 암호를 함께 넣어 주세요."
)
LOCK_UNLOCK = "잠금 풀기"
LOCK_RELOCK = "다시 잠그기"
LOCK_UNLOCKED = "잠금을 풀었어요."
LOCK_RELOCKED = "다시 잠갔어요."
LOCK_WRONG = "암호가 맞지 않아요."
LOCK_NEED_PW = "담당자 암호를 넣어 주세요."
LOCK_WEAK = "암호는 8자 이상이어야 해요."
LOCK_MISMATCH = "새 암호 두 칸이 서로 달라요."
LOCK_WAIT = "암호를 여러 번 틀렸어요. {sec}초 뒤에 다시 해 주세요."
LOCK_FORGOT = "암호를 잊으면 되살릴 수 없어요. 오름 폴더의 키 잠금 파일을 지우고 키를 다시 넣어야 해요."
LOCK_BROKEN = "키 잠금 파일을 읽을 수 없어요. 오름 폴더의 키 잠금 파일을 지우고 키를 다시 넣어 주세요."
LOCK_CHANGE = "암호 바꾸기"
LOCK_CHANGE_GO = "새 암호로 바꾸기"
LOCK_CHANGE_DONE = "암호를 바꿨어요."
# 센터 담당자가 PC를 반납하거나 넘길 때 (2026-11-11 여러 이용자 대책). 저장된 키가 있을 때만 보임
KEYS_REMOVE_NOTE = (
    "PC를 반납하거나 넘기기 전에, 이 PC에 저장된 키를 지워요. 지운 키는 다시 넣어야 쓸 수 있어요."
)
KEYS_REMOVE_OK = "저장된 키 {n}개를 지워도 돼요"
KEYS_REMOVE_GO = "키 지우기"
KEYS_REMOVE_DONE = "저장된 키 {n}개를 이 PC의 오름 폴더에서 지웠어요. 담당자 암호도 함께 지워졌어요."
SETTING_MODEL = "AI 모델"
SETTING_MODEL_OPTION = "{name}"  # 가격은 빼고 이름만 (2026-11-10 화면 점검). 키 여부는 뒤에 붙음
REVISIT_FAIL = "재방문 코드를 불러오지 못했어요: {why}"
REVISIT_LOADED = "재방문 코드로 계획을 불러왔어요. 같은 파일을 넣으면 같은 결과가 나와요."
SETTING_SYNTHETIC = "가상 데이터로 미리 보기"
SETTING_SYNTHETIC_HELP = (
    "내장 데이터가 기간을 덮지 않을 때, 같은 모양의 가상 데이터로 화면 전체를 확인해요. "
    "센터 CSV 읽기는 건너뛰어요."
)
ERROR_TITLE = "진행할 수 없어요"
# 오류 종류(KeyError 등 영어)는 화면에 쓰지 않고 «오름 서버» 창에만 남김 (2026-11-10 실패 문구 점검)
ERROR_UNEXPECTED = (
    "예상하지 못한 문제로 {what}을 마치지 못했어요. 계획을 바꾸거나 «새 질문»으로 다시 해 주세요. "
    "계속되면 «오름 서버» 창(검은 창)에 나온 마지막 몇 줄을 담당자에게 알려 주세요."
)
REGION_LEVEL_KO = {
    "emd": "읍면동",
    "bjd": "법정동",
    "station": "정류소",
    "grid": "격자",
    "observatory": "관측소",
    "none": "지역 없음",
}

# 오래 걸리는 작업 (여러 번 눌러도 한 번만 돌고, 도는 동안 버튼은 잠김)
JOB_PLAN = "계획을 세우는 중이에요…"
JOB_PLAN_NOTE = (
    "AI가 데이터 명세를 찾아 계획을 짜요. AI 응답 속도에 따라 최대 1분까지 걸릴 수 있어요. "
    "끝날 때까지 버튼은 잠기니 기다려 주세요."
)
JOB_PLAN_DONE = "계획을 세웠어요"
JOB_ANALYZE = "분석하는 중이에요…"
JOB_ANALYZE_NOTE = (
    "데이터 합치기 → 비교 지역 고르기 → 가짜 사건 계산 → 검사 순서로 돌아요. "
    "PC 사양과 데이터 양에 따라 최대 2분까지 걸릴 수 있어요. 끝날 때까지 버튼은 잠기니 기다려 주세요."
)
JOB_ANALYZE_DONE = "분석을 마쳤어요"
JOB_REPORT = "보고서를 만드는 중이에요…"
JOB_REPORT_NOTE = (
    "쉬운 설명 쓰기(AI) → 그림·표 그리기 → 반출 점검 → 보고서 저장 순서로 돌아요. "
    "PC 사양과 AI 응답 속도에 따라 최대 1분까지 걸릴 수 있어요. 끝날 때까지 버튼은 잠기니 기다려 주세요."
)
JOB_REPORT_DONE = "보고서를 만들었어요"
REPORT_ALREADY = "이 선택으로 만든 보고서가 아래에 있어요. 묶음이나 그림 선택을 바꾸면 다시 만들 수 있어요."
REPORT_ALREADY_PLAIN = "이 계획으로 만든 보고서가 아래에 있어요."

# 화면 모양 (카드 제목은 질문형, 판정은 짧은 배지)
VERDICT_SHORT = {"strong": "근거 강함", "weak": "근거 약함", "none": "근거 없음", "undecidable": "판단 불가"}
STRIP_ARIA = "가짜 사건들 사이에서 실제 사건의 위치"
STRIP_ZERO = "차이 없음"
# 회색 점이 무엇인지는 비교 방식마다 다름. 전에는 모두 «행사가 없던 때»라고 했는데, 지역 비교의 회색 점은
# 다른 «때»가 아니라 다른 «지역»임 (2026-11-13 사용자 피드백으로 고치며 확인)
STRIP_NOTE = {
    "spatial": "회색 점 {n}개는 사건이 없었던 다른 지역들이에요. 같은 날짜에 그 지역에서 사건이 있었다고 "
    "치고 똑같이 계산했어요 («가짜 사건»).",
    "multi": "회색 점 {n}개는 사건이 없었던 다른 지역 묶음들이에요. 같은 날짜에 그 묶음에서 사건이 "
    "있었다고 치고 똑같이 계산했어요 («가짜 사건»).",
    "temporal": "회색 점 {n}개는 같은 지역의 다른 시기들이에요. 그때 사건이 있었다고 치고 "
    "똑같이 계산했어요 («가짜 사건»).",
    "staggered": "회색 점 {n}개는 시작일을 다른 지역들에 바꿔 배정해 똑같이 계산한 것이에요 («가짜 사건»).",
}
STRIP_NOTE_READ = " 색 점이 실제 사건이고, 오른쪽일수록 비교 지역보다 많았다는 뜻이에요."
STRIP_NOTE_NONE = " 실제 사건만큼 크게 벌어진 가짜 사건은 없어요."
STRIP_NOTE_SOME = " 실제 사건만큼 크게 벌어진 가짜 사건이 {m}개 있어요."
# 가로 위치의 단위와 마우스 올리기 (2026-11-13: 점이 어느 지역인지, 가로축이 무엇인지 화면에 없었음)
STRIP_NOTE_AXIS = " 가로 위치는 평소 흔들림의 몇 배로 벌어졌는지이고, 위아래 위치에는 뜻이 없어요."
STRIP_NOTE_HOVER = "점에 마우스를 올리면 어느 지역(시기)인지와 숫자가 보여요."
STRIP_TIP = "{who}: 비교 지역보다 {pct:+.1f}%, 평소 흔들림의 {z:+.1f}배"
STRIP_TIP_REAL = "실제 사건 ({target})"
STRIP_TIP_WHEN = "{start}에 시작했다고 친 경우"
STRIP_LEFT = "← 비교 지역보다 적음"
STRIP_RIGHT = "비교 지역보다 많음 →"
STRIP_REAL = "실제 사건"
# 통계 기호(p·z·N)는 화면 코드가 항목 이름 뒤에 붙임 (이 파일에는 영어를 두지 않음)
# «자세히» 표 (전에는 «p = 0.0244, z = 4.3201»만 있어 무슨 숫자인지 알 수 없었음, 2026-11-13)
DETAIL_HEAD = "| 항목 | 값 | 뜻 |\n| --- | --- | --- |"
DETAIL_EFFECT = "사건 직전을 평소로 놓고 잰 대상 지역과 비교 지역의 차이"
DETAIL_P = (
    "우연일 가능성",
    "가짜 사건까지 합친 것 가운데 실제 사건만큼 크게 벌어진 비율. 작을수록 우연으로 보기 어려워요",
)
DETAIL_Z = ("평소 흔들림 대비", "달라진 폭이 사건 직전 평소 흔들림 폭의 몇 배인지")
DETAIL_N = ("가짜 사건 수", "비교해 본, 사건이 없었던 경우의 수")
DETAIL_PRETREND = (
    "사건 전 흐름 검사",
    "사건 전부터 이미 비교 지역과 벌어지고 있었는지. "
    "{fail} 이하면 판단 불가, {warn} 이하면 판정을 한 단계 낮춰요",
)
DETAIL_REGIONS = "비교 지역 (괄호는 사건 전 움직임이 닮은 정도, 1에 가까울수록 닮음): {items}"
# («N번 중 k번꼴»은 바로 아래 «우연일 가능성은?» 타일에 있어 여기서는 뺌, 2026-11-06 디자인 점검)
CARD_ASK = "무엇이 궁금한가요?"
ASK_LEAD = "행사나 사업의 이름, 지역, 날짜를 적어 주세요. «추천»을 누르면 예시가 채워져요."
CARD_PLAN = "이렇게 분석해요"
CARD_PLAN_WHAT = "무엇을"
CARD_PLAN_WHAT_LINE = "{names}, 지표 {metric}"
CARD_PLAN_WHERE = "어디서"
CARD_PLAN_WHEN = "언제"
CARD_HUB = "허브 데이터는?"
CARD_CENTER = "받을 센터 CSV는?"
CARD_RESULT = "효과가 있었나?"
# 결과 화면 맨 위: 결론 문장에 없는 지역·지표·날짜와 «사건»의 뜻 (2026-11-13)
CARD_ASKED = "무엇을 분석했나"
ASKED_LINE = "{where}, {what}, {label} {when}"
ASKED_EVENT = "아래에서 사건은 이 분석에서 효과를 보려는 행사·사업을 가리켜요."
# 결과 화면 맨 위 «한눈에 보기» (2026-11-15: 결론·방법·주의할 점을 한 번에 볼 자리가 없었음). 보고서도 같은 말
GLANCE_TITLE = "한눈에 보기"
GLANCE_TARGET = "대상"
GLANCE_HOW = "방법"
GLANCE_RESULT = "결과"
GLANCE_CAUTION = "주의"
GLANCE_VERDICT = "{verdict}: {text}"
GLANCE_STATUS_GROWTH = "전년 같은 기간 대비 {pct}"
GLANCE_STATUS_RANK = "{of}곳 중 {rank}위"
# 네 줄은 oreum.report.render.glance_lines 한 곳에서 만들고, 화면은 해요체·보고서 문서는 _DOC의 합니다체를 씀.
# 전에는 화면과 보고서가 따로 만들어 대상·방법·결과 줄이 서로 달랐음 (2026-11-16)
GLANCE_STATUS_NONE = "보여 줄 숫자가 없어요. 까닭은 아래 «{section}»에 있어요."
GLANCE_STATUS_NONE_DOC = "보여 줄 숫자가 없습니다. 까닭은 아래 «{section}»에 있습니다."
GLANCE_STATUS_NONE_PLAIN = "보여 줄 숫자가 없어요."
GLANCE_STATUS_NONE_PLAIN_DOC = "보여 줄 숫자가 없습니다."
# 효과 판정 계획인데 효과를 계산하지 못한 때 (화면에는 빨간 «효과는 판정할 수 없어요» 상자가 따로 뜸).
# 전에는 방법 줄이 «(효과 판정)»이라고만 하고 주의 줄은 «따로 걸린 것은 없어요»였음 (2026-11-16)
GLANCE_HOW_FAILED = " 이번에는 효과를 계산하지 못해 현황만 냈어요."
GLANCE_HOW_FAILED_DOC = " 이번에는 효과를 계산하지 못해 현황만 냈습니다."
GLANCE_RESULT_FAILED = "효과는 판정하지 못했어요. 현황만 냈어요: {status}"
GLANCE_RESULT_FAILED_DOC = "효과는 판정하지 못했습니다. 현황만 냈습니다: {status}"
GLANCE_RESULT_FAILED_NONE = "효과는 판정하지 못했어요. 현황에도 보여 줄 숫자가 없어요."
GLANCE_RESULT_FAILED_NONE_DOC = "효과는 판정하지 못했습니다. 현황에도 보여 줄 숫자가 없습니다."
GLANCE_CAUTION_FAILED = "효과를 판정하지 못한 까닭: {why}"
GLANCE_CAUTION_FAILED_UNKNOWN = "효과를 판정하지 못했어요."
GLANCE_CAUTION_FAILED_UNKNOWN_DOC = "효과를 판정하지 못했습니다."
# 판단 불가: 결과 줄은 판정만, 까닭은 주의 줄에 (전에는 주의 줄이 «따로 걸린 것은 없어요»였음, 2026-11-16)
GLANCE_UNDECIDABLE = "이 데이터로는 판단할 수 없어요."
GLANCE_UNDECIDABLE_DOC = "이 데이터로는 판단할 수 없습니다."
# 지역이 여럿인 현황: 결과 줄을 지역마다 «애월읍 전년 대비 +2.1%, 43곳 중 6위»로, 지역 사이는 « / ».
# 전에는 지역을 더한 값 하나(«전년 같은 기간 대비 +1.3%»)만 나와 지역을 비교할 수 없었음
GLANCE_REGION = "{emd} {numbers}"
GLANCE_REGION_GROWTH = "전년 대비 {pct}"
GLANCE_REGION_NO_GROWTH = "전년 대비 없음"
GLANCE_REGION_SEP = " / "
GLANCE_CAUTION_UNDECIDABLE = "판단할 수 없는 까닭: {why}"
# 가상 데이터 결과는 주의 줄 맨 앞에 (전에는 안내 상자가 한눈에 보기 아래에만 있었음, 2026-11-16)
GLANCE_SYNTHETIC = "가상 데이터로 만든 결과예요. 실제 값이 아니에요."
GLANCE_SYNTHETIC_DOC = "가상 데이터로 만든 결과입니다. 실제 값이 아닙니다."
GLANCE_NO_CAUTION = "따로 걸린 것은 없어요."
GLANCE_NO_CAUTION_DOC = "따로 걸린 것은 없습니다."  # 보고서 문서용
# 한계 구획이 있을 때만 붙임 (한계가 없는데 «아래에 있어요»라고 했음, 2026-11-16)
GLANCE_LIMITS_BELOW = " 데이터의 한계는 아래에 있어요."
GLANCE_LIMITS_BELOW_DOC = " 데이터의 한계는 아래에 있습니다."
GLANCE_CAUTION_MORE = " (이 밖에 {n}건)"
# 번호 붙은 구획의 이름. 번호는 oreum.report.render.section_numbers 한 곳에서 정해 화면과 보고서가 같음
# (효과 판정이 없으면 «근거»가 없고, 한계가 없으면 «한계»가 없음)
SECTION_RESULT = "결과"
SECTION_EVIDENCE = "근거"
SECTION_LIMITS = "한계"
SECTION_TAKE = "보고서와 반출"
SECTION_TAKE_DOC = "출처와 재방문 코드"  # 보고서 문서의 마지막 구획
SECTION_LABEL = "{no:02d} {name}"
# 보고서 문서(Word·PDF)의 짜임 (2026-11-17): 화면과 같은 번호 대신 문서다운 구획 이름
REPORT_KICKER = "오름 분석 보고서"
REPORT_HUB = "제주데이터허브"
REPORT_PROVIDER = "데이터 제공: {who}"
REPORT_FOOT = "재방문 코드 {code}, 오름 실행 {run}"
REPORT_TITLE_KIND = {"status": "현황", "islandwide": "예년 대비"}  # 질문 없이 온 계획의 제목 끝말
REPORT_TITLE_EFFECT = "효과 분석"
REPORT_SUMMARY = "핵심 요약"
REPORT_SECTION = "{no}. {name}"
REPORT_SECTIONS = {
    "overview": "분석 개요",
    "result": "분석 결과",
    "evidence": "근거 자료",
    "limits": "해석할 때 유의할 점",
    "take": "출처와 분석 방법",
}
REPORT_ROW_DATA = "데이터"
REPORT_ROW_CODE = "재방문 코드"
REPORT_FIG = "[그림 {n}] {title}"
# 보고서 그림 안의 제목: 그림의 종류가 아니라 그 그림이 말하는 것 (2026-11-18 사용자: 그림만 보고는
# 무슨 내용인지 알기 어려웠음. 제목이 «추이 (지수)»·«추이 (수준)»이었음)
FIG_TITLE_EVENT = "사건 기간에 비교 지역보다 {pct:.1f}% {more}습니다"
FIG_TITLE_PLACEBO = "실제 사건만큼 벌어지는 경우는 {n}번 중 {k}번꼴입니다"
FIG_TITLE_PLACEBO_PLAIN = "가짜 사건과 비교"
FIG_TITLE_WHOLE = "조회 기간 전체의 흐름 (참고)"
FIG_TITLE_GROWTH = "기간 안의 흐름 (기간 전체로는 전년 같은 기간보다 {pct:.1f}% {way}습니다)"
FIG_TITLE_TREND = "기간 안의 흐름"
FIG_TITLE_LEVEL = "값 그대로 (100으로 맞추기 전)"
# 그림 바로 아래에 붙는 «읽는 법» (그림 번호 줄 다음)
FIG_READ = {
    "fig_event": (
        "읽는 법: 초록 선이 대상 지역, 회색 선이 비교 지역 평균입니다. 사건 직전을 100으로 맞췄으니, "
        "노란 띠(사건 기간)에서 두 선이 벌어진 만큼이 차이입니다. 아래 칸은 그 차이를 %로 그린 것입니다."
    ),
    "fig_placebo": (
        "읽는 법: 회색은 사건이 없던 다른 지역에 같은 날짜로 똑같이 계산한 값(가짜 사건)입니다. "
        "초록(실제 사건)이 회색 무리에서 멀리 떨어져 있을수록 우연으로 보기 어렵습니다."
    ),
    "fig_index": (
        "읽는 법: 기간 평균을 100으로 놓은 선입니다. 100보다 위면 평소보다 많았던 때, 아래면 적었던 때입니다."
    ),
    "fig_index_whole": (
        "읽는 법: 사건 앞 비교 기간까지 모두 그린 참고 그림입니다. 기간 평균을 100으로 놓았습니다. "
        "사건 기간(노란 띠) 밖의 봉우리는 명절이나 연휴 같은 다른 때이고, 판정과는 상관없습니다."
    ),
    "fig_level": (
        "읽는 법: 평균을 100으로 맞추기 전의 값을 그대로 막대로 그렸습니다. "
        "위 그림과 모양은 같고 세로축의 값만 다릅니다."
    ),
}
REPORT_TBL = "[표 {n}] {title}"
REPORT_SRC = "자료: {src}"
CHIP_PLACEBO = "가짜 사건 {n}번과 비교"

# 소개(랜딩) 화면: 화면을 열 때마다 묻기 앞에 한 번 (2026-11-15 사용자 요청). 사이드바 없이 한 화면으로
LANDING_HOME = "오름 소개"  # 머리글에서 소개로 돌아가는 단추
# 핵심은 «데이터를 다룰 줄 몰라도 받고, 분석하고, 보고서까지». 행사 효과는 그중 하나의 예 (2026-11-15 사용자)
LANDING_TITLE = "데이터를 다룰 줄 몰라도, 분석은 오름이 해요"  # 쉼표 뒤에서 줄을 바꿔 그림
LANDING_LEAD = (
    "궁금한 것을 한국어로 적거나 입력 폼에서 고르면 오름이 분석 계획을 세워요. 제주데이터허브 데이터는 "
    "들어 있어 바로 쓰고, 비교와 판정도 대신 해요. 결과는 반출 전 점검까지 마친 보고서로 받아 가요."
)
LANDING_START = "시작하기"
LANDING_START_NOTE = "제주데이터허브 데이터가 함께 들어 있어 바로 해 볼 수 있어요."
LANDING_EXAMPLE_TAG = "예시 결과"
# 예시는 ASK_EXAMPLES에서 고른 질문. 아래 줄은 이 질문을 실제로 돌린 결과 그대로 (시험이 맞춰 봄)
LANDING_EXAMPLE = "방어축제"
LANDING_EXAMPLE_ROWS = (
    ("대상", "대정읍, 읍면동 단위 내국인 유동인구 방문인구, 사건 기간 2024-11-28 ~ 2024-12-01"),
    ("결과", "근거 강함: 사건 기간에 비교 지역보다 44.6% 많았어요."),
)
LANDING_EXAMPLE_PLACEBO = 40  # 가짜 사건 수 (CHIP_PLACEBO에 넣음)
LANDING_STEPS_TITLE = "세 단계면 돼요"
LANDING_TAKE_TITLE = "이렇게 받아 가요"
LANDING_TAKE_VERDICT = (
    "판정",
    "효과가 있었는지를 근거 강함, 근거 약함, 근거 없음, 판단 불가 넷 중 하나로 알려 드려요.",
)
LANDING_TAKE_CHECK = (
    "반출 전 점검",
    "센터 밖으로 가져갈 수 있는 기준에 맞는지 파일을 만들기 전에 점검해요. "
    "하나라도 걸리면 파일을 만들지 않아요.",
)
LANDING_TRUST_TITLE = "믿고 쓸 수 있게"
LANDING_TRUST = (
    ("원본은 이 PC 안에", "원본 데이터는 이 PC 밖으로 나가지 않아요."),
    (
        "판정은 정해 둔 규칙이",
        "판정은 공개된 규칙이 하고, AI는 계획과 설명 문장만 도와요. AI 키가 없어도 판정은 같아요.",
    ),
    ("우연인지 가려요", "실제 사건을 가짜 사건 여러 개와 비교해, 우연으로도 나올 만한 차이인지 따져요."),
)
LANDING_END = "궁금한 것을 적어 보세요. 나머지는 오름이 할게요."
LANDING_FOOTER = (
    "데이터: 제주데이터허브, 기상청 강수 자료, 제주빅데이터센터 데이터(센터 PC에서 받은 것만)",
    "제주 AI·빅데이터 활용 AI Agent 개발 챌린지 출품작",
)
CARD_CHECKS = "믿어도 되나?"
CARD_STATUS = "전년·다른 지역과 비교하면?"
CARD_LIMITS = "알아 둘 한계"
CARD_REPORT = "보고서로 받아 가기"
# 받아 갈 수 있는 것을 이름과 한 줄 설명으로 (2026-11-15: 단추 하나라 무엇이 만들어지는지 누르기 전엔 몰랐음).
# 만드는 방식과 반출 점검은 그대로이고, 보여 주기만 합니다
TAKE_INTRO = (
    "«보고서 만들기»를 누르면 아래 것들을 한 번에 만들어요. 반출 점검에 하나라도 걸리면 파일을 만들지 않아요."
)
TAKE_REPORT = (
    "Word·PDF 보고서",
    "핵심 요약, 분석 개요, 결과와 근거 그림, 유의할 점이 한 문서에 들어 있어요. "
    "같은 내용을 Word와 PDF 두 파일로 만들어요. "
    "사업계획서나 보고에 붙일 때 써요.",
)
TAKE_FIGURES = (
    "그림·표 파일",
    "추이 그림이에요. 효과 판정이면 가짜 사건과 비교한 그림도, 전년 대비를 낼 수 있으면 전년 대비 표도 "
    "함께 만들어요. 공개 데이터의 현황이면 월별·요일별 표도 만들어요. "
    "회의나 발표에서 한 장으로 보여 줄 때 써요.",
)
TAKE_REASON = ("반출 신청 문안", "센터에 반출을 신청할 때 파일마다 적을 사유를 미리 써 둔 글이에요.")
TAKE_CODE = (
    "재방문 코드",
    "다음에 와서 같은 분석을 다시 할 때 넣는 코드예요. 이 화면 아래와 보고서에 적혀 있어요.",
)
CARD_EXPLAIN = "한마디로?"
TILE_EFFECT_Q = "얼마나 달라졌나?"
TILE_CHANCE_Q = "우연일 가능성은?"
TILE_REGIONS_Q = "무엇과 비교했나?"
UNDECIDABLE_NUMBERS = "판단할 수 없어 효과 숫자는 크게 보여 주지 않아요. 참고용 숫자는 «자세히»에 있어요."
FORM_WHERE_HINT = "읍면동을 고르세요"

# 전체 점검(2026-11-05)에서 고친 문구
# «통신 자료»만으로는 무슨 말인지 읽히지 않았음 (2026-11-13 사용자 제보). 화면 «알아 둘 한계»와 보고서에 나옴
# 유동인구 값은 사람 수가 아님: 허브 설명에 단위가 없고, 내국인 거주인구를 제주 전체로 더하면 하루 약
# 1,186만(제주 인구의 18배쯤), 허브 견본도 «성산읍 60대 여성 거주인구 18,964». 그래서 값에 «명»을 붙이지
# 않음 (oreum.analysis.facts.UNITS, 2026-11-17)
# 무엇을 센 값인지까지 (2026-11-17 사용자: «명»이 없으면 이 숫자는 무엇인가). 허브 명세에는 셈법이 없어
# 값으로 확인한 사실만 적음: 거주인구를 제주 전체로 더하면 주민 수의 18배쯤 (docs/idea.md)
LIMIT_POP_ESTIMATE = (
    "유동인구는 사람 수를 직접 센 값이 아니라, 이동통신사가 통신 자료로 그 지역에 머문 양을 추정한 값입니다. "
    "실제 인원의 여러 배로 나옵니다 (제주 전체의 거주인구 값은 주민 수의 약 18배). "
    "«몇 명»으로 읽지 말고, 지역끼리 시기끼리 많고 적음을 비교하는 눈금으로 써 주세요."
)
LIMIT_CN_ONLY = "외국인 전체가 아니라, 중국 국적의 단기체류 방문자만 센 값입니다."
LIMIT_FOREIGN_SHORT = (
    "외국인 가운데 단기체류자(관광객 등)의 방문만 센 값입니다. "
    "장기체류 외국인(주민·근로자 등)은 들어 있지 않습니다."
)
LIMIT_FOREIGN_LONG = (
    "외국인 가운데 장기체류자(주민·근로자 등)가 그 지역에 머무는 거주인구만 센 값입니다. "
    "관광객 같은 단기체류 외국인은 들어 있지 않고, 등록 외국인 수와는 다릅니다."
)
LIMIT_OTHER_EVENTS = "같은 기간에 다른 행사·사업이 있었다면 그 영향이 섞여 있을 수 있습니다."
LIMIT_SPILLOVER = "이웃 지역으로 번진 효과는 비교에서 빼지 못할 수 있습니다."
STATUS_RANK = "{of}곳 중 순위 (기간 합계)"
# 순위 풀이 (전에는 «41곳 중 순위 18위»만 있어 무엇을 어떻게 견준 것인지 알 수 없었음, 2026-11-13)
STATUS_RANK_NOTE = "{start}~{end}의 {metric} 합계가 큰 순서로 읍면동 {of}곳을 줄 세운 순위예요."
STATUS_RANK_LESS = " 전체 {total}곳 가운데 이 기간에 자료가 없거나 빈 날이 있는 {n}곳은 뺐어요."
STATUS_RANK_NOT_EFFECT = " 지역의 규모를 비교한 것이라, 사건의 효과와는 다른 숫자예요."
STATUS_NO_YOY_MISSING = "받지 못한 달({months})이 있어 전년 대비 증감률을 내지 않았어요."
STATUS_NO_YOY_MISSING_DOC = "받지 못한 달({months})이 있어 전년 대비 증감률을 내지 않았습니다."
STATUS_NO_YOY_CENTER = "받은 파일에 전년 같은 기간이 없어 전년 대비 증감률은 내지 않았어요."
STATUS_NO_YOY_CENTER_DOC = "받은 파일에 전년 같은 기간이 없어 전년 대비 증감률은 내지 않았습니다."
# 전에는 빈 날 때문인데도 «전년 같은 기간이 없어»라고 잘못 알렸음 (2026-11-10)
STATUS_NO_YOY_GAP = (
    "{emds}의 허브 자료에 이 기간이나 전년 같은 기간의 빈 날이 있어 전년 대비 증감률은 내지 않았어요."
)
STATUS_NO_YOY_GAP_DOC = (
    "{emds}의 허브 자료에 이 기간이나 전년 같은 기간의 빈 날이 있어 전년 대비 증감률은 내지 않았습니다."
)
# 지역이 여럿인 현황: 카드에 지역마다 전년 대비와 순위를 나란히 (2026-11-16). 합친 값은 아래 한 줄로 남김
STATUS_GROWTH = "전년 같은 기간 대비"
STATUS_REGION_NONE = "없음"
STATUS_REGIONS_SUM = "{n}곳을 합친 값으로는 전년 같은 기간 대비 {pct}예요."
# 보고서 «결과»의 틀 문장 (지역마다 한 문장, 읍·면·동은 모두 받침으로 끝나 «은»). way는 «늘었»·«줄었»
REGION_TEXT_BOTH = (
    "{emd}은 전년 같은 기간보다 {pct:.1f}% {way}고, 조회 기간 합계로 {of}곳 가운데 {rank}위입니다."
)
REGION_TEXT_GROWTH = "{emd}은 전년 같은 기간보다 {pct:.1f}% {way}습니다."
REGION_TEXT_RANK = "{emd}은 조회 기간 합계로 {of}곳 가운데 {rank}위입니다."
REGION_TEXT_NO_GROWTH = " 전년 같은 기간 대비는 내지 못했습니다."
REGIONS_SUM_TEXT = "{n}곳을 합치면 전년 같은 기간보다 {pct:.1f}% {way}습니다."
# 현황에서 더 읽어 낸 값 (2026-11-17): 규모(합계·평균), 시기(가장 많은 달·적은 달), 요일(평일 대 주말).
# 전에는 현황의 숫자가 전년 대비와 순위 둘뿐이라 «언제 제일 많이 오나», «하루에 몇 명»에 답하지 못했음.
# 값(수준)은 공개 데이터(O등급)에서만 글·표로 내고, 센터 데이터(R등급)는 달 이름과 많고 적음만 (gate G2).
# 문장은 보고서 «결과» 구획에 쓰는 합니다체이고, 화면은 타일로 보여 줍니다
FACT_MONTH = "{y}년 {m}월"
# 유동인구 값 뒤에 붙이는 말 (단위가 빈 글자인 지표: oreum.analysis.facts.UNITS)
FACT_NOT_PEOPLE_DOC = " 사람 수가 아니라 통신 자료로 추정한 유동인구 값이며, 크기를 비교하는 눈금입니다."
FACT_NOTE_NOT_PEOPLE = (
    "합계와 평균은 사람 수가 아니라, 통신 자료로 그 지역에 머문 양을 추정한 유동인구 값이에요. "
    "실제 인원의 여러 배로 나오니 «몇 명»이 아니라 다른 지역·다른 시기와 비교하는 눈금으로 봐 주세요."
)
FACT_SIZE_D_DOC = "조회 기간 합계는 {total}{unit}이고, 하루 평균 {mean}{unit}입니다."
FACT_SIZE_M_DOC = "조회 기간 합계는 {total}{unit}이고, 한 달 평균 {mean}{unit}입니다."
FACT_MEAN_D_DOC = "조회 기간의 하루 평균은 {mean}{unit}입니다."
FACT_MEAN_M_DOC = "조회 기간의 한 달 평균은 {mean}{unit}입니다."
FACT_GAPS_D_DOC = " 자료가 없는 {n}일은 빼고 셌습니다."
FACT_GAPS_M_DOC = " 자료가 없는 {n}개월은 빼고 셌습니다."
FACT_PEAK_D_DOC = "하루 평균으로 보면 {peak}이 가장 많았고 {low}이 가장 적었습니다."
FACT_PEAK_M_DOC = "{peak}이 가장 많았고 {low}이 가장 적었습니다."
FACT_PEAK_VALUES_D_DOC = " 하루 평균 {pv}{unit}과 {lv}{unit}으로 {ratio:.1f}배 차이입니다."
FACT_PEAK_VALUES_M_DOC = " {pv}{unit}과 {lv}{unit}으로 {ratio:.1f}배 차이입니다."
FACT_PEAK_RATIO_DOC = " 가장 많은 달이 가장 적은 달의 {ratio:.1f}배입니다."
# 차이가 작으면 «1.0배 차이»가 되어 버려 %로 씀 (2026-11-17 검토)
FACT_PEAK_VALUES_D_SMALL_DOC = " 하루 평균 {pv}{unit}과 {lv}{unit}으로 차이는 {pct:.1f}%입니다."
FACT_PEAK_VALUES_M_SMALL_DOC = " {pv}{unit}과 {lv}{unit}으로 차이는 {pct:.1f}%입니다."
FACT_PEAK_RATIO_SMALL_DOC = " 두 달의 차이는 {pct:.1f}%입니다."
FACT_PEAK_PARTIAL_DOC = " 달 중간에서 시작하거나 끝난 달, 빈 날이 있는 달은 비교에서 뺐습니다."
# 통째로 없는 달 (받지 못한 센터 파일, 허브가 내주지 않은 달): 있는 달끼리만 비교했음을 알림 (2026-11-17)
FACT_PEAK_GAPS_DOC = " 자료가 없는 달은 비교에 넣지 못했습니다."
FACT_DOW_DOC = "주말 하루 평균은 평일 하루 평균의 {ratio:.2f}배입니다."
FACT_DOW_VALUES_DOC = "주말 하루 평균({we}{unit})은 평일 하루 평균({wd}{unit})의 {ratio:.2f}배입니다."
FACT_DOW_WORD_DOC = {
    "more": "주말이 평일보다 많았습니다.",
    "less": "주말이 평일보다 적었습니다.",
    "same": "주말과 평일이 비슷했습니다.",
}
FACT_DOW_WORD = {"more": "주말이 많음", "less": "평일이 많음", "same": "비슷함"}  # 타일 값 (R등급)
FACT_REGIONS_PEAK_DOC = "가장 많은 달은 {items}입니다."
# 지역이 여럿인 현황에서 초점(규모, 지역 비교)에 답하는 본문 첫 문장. 전에는 요약과 표 순서만 초점을 따랐음
# (2026-11-18 사용자). 값은 공개 데이터에서만 씀
FACT_REGIONS_SIZE_DOC = "조회 기간 합계는 {items}입니다."
FACT_REGIONS_MEAN_DOC = "{label}은 {items}입니다."
FACT_REGIONS_TOP_DOC = "조회 기간 합계로 보면 {top}이 가장 많았고 {bottom}이 가장 적었습니다."
FACT_REGIONS_TOP_TWO_DOC = "조회 기간 합계로 보면 {top}이 {bottom}보다 많았습니다."
FACT_REGIONS_PEAK_ITEM = "{emd} {month}"
FACT_REGIONS_DOW_DOC = "주말 하루 평균을 평일 하루 평균으로 나누면 {items}입니다."
FACT_REGIONS_DOW_ITEM = "{emd} {ratio:.2f}배"
FACT_REGIONS_DOW_WORD_DOC = "주말과 평일 비교: {items}."  # 센터 데이터: 값 없이 (예: 애월읍 주말이 많음)
FACT_REGIONS_DOW_WORD_ITEM = "{emd} {word}"
FACT_TILE_TOTAL = "기간 합계"
FACT_TILE_MEAN = {"D": "하루 평균", "M": "한 달 평균"}
FACT_TILE_PEAK = "가장 많은 달"
FACT_TILE_LOW = "가장 적은 달"
FACT_TILE_DOW = "주말 ÷ 평일"
FACT_TILE_DOW_VALUE = "{ratio:.2f}배"
FACT_NOTE_PEAK = {
    "D": (
        "달마다 날 수가 달라 하루 평균으로 비교했어요. "
        "달 중간에서 시작하거나 끝난 달, 빈 날이 있는 달은 뺐어요."
    ),
    "M": "보는 기간 안의 달끼리 비교했어요.",
}
FACT_NOTE_DOW = (
    "주말(토·일)의 하루 평균을 평일(월~금)의 하루 평균으로 나눈 값이에요. 1보다 크면 주말이 더 많아요. "
    "공휴일은 따로 가리지 않았어요."
)
FACT_NOTE_DOW_R = "주말(토·일)과 평일(월~금)의 하루 평균을 비교했어요. 공휴일은 따로 가리지 않았어요."
FACT_NOTE_GAPS = {"D": "자료가 없는 {n}일은 빼고 셌어요.", "M": "자료가 없는 {n}개월은 빼고 셌어요."}
FACT_NOTE_GAPS_REGIONS = "자료가 없는 날은 빼고 셌어요 ({items})."
FACT_NOTE_GAPS_ITEM = {"D": "{emd} {n}일", "M": "{emd} {n}개월"}
FACT_NOTE_R = (
    "센터 데이터는 반출 규정 때문에 합계·평균 같은 값을 글이나 표로 내지 않아요. "
    "달과 요일의 많고 적음만 알려 드려요."
)
FACT_MONTHS_OPEN = "월별로 보기"
FACT_DOW_OPEN = "요일별로 보기"
FACT_COL_MONTH = "월"
FACT_COL_TOTAL = "합계"
FACT_COL_VALUE = "값"
FACT_COL_DOW = "요일"
FACT_COL_REGION = "지역"
FACT_COL_GROWTH = "전년 대비"
FACT_COL_RANK = "순위"
FACT_DOW_NAMES = ["월", "화", "수", "목", "금", "토", "일"]
FACT_TABLE_MONTH = {"D": "월별 합계와 하루 평균", "M": "월별 값"}
FACT_TABLE_MONTH_REGIONS = {"D": "월별 하루 평균 (지역별)", "M": "월별 값 (지역별)"}
FACT_TABLE_PART = "{title} ({i}/{n})"  # 줄이 많아 여러 장으로 나눈 표
FACT_TABLE_DOW = "요일별 하루 평균"
FACT_TABLE_REGIONS = "지역 비교"
FACT_RANK_CELL = "{of}곳 중 {rank}위"
FACT_NONE = "-"
# 보고서 초점 (2026-11-17): 현황 보고서가 무엇에 먼저 답할지. AI가 질문을 보고 고르고(계획의 focus),
# 사용자가 계획 확인에서 바꿀 수 있음. 첫 줄과 순서만 달라지고 계산은 모두 함. 맞지 않으면 추세
FOCUS_NAME = {"trend": "추세", "when": "시기", "where": "지역 비교", "size": "규모"}
FOCUS_TEXT = {
    "trend": "추세: 전년과 비교한 변화와 순위를 먼저 답해요",
    "when": "시기: 언제 많고 적은지를 먼저 답해요",
    "where": "지역 비교: 지역마다의 값을 나란히 놓고 답해요",
    "size": "규모: 합계와 평균을 먼저 답해요",
}
FOCUS_TEXT_DOC = {
    "trend": "추세: 전년과 비교한 변화와 순위를 먼저 답합니다",
    "when": "시기: 언제 많고 적은지를 먼저 답합니다",
    "where": "지역 비교: 지역마다의 값을 나란히 놓고 답합니다",
    "size": "규모: 합계와 평균을 먼저 답합니다",
}
GLANCE_FOCUS = "초점"
GLANCE_FOCUS_WHEN = "가장 많은 달 {peak}, 가장 적은 달 {low}"
GLANCE_FOCUS_WHEN_REGIONS = "가장 많은 달: {items}"
GLANCE_FOCUS_SIZE = "기간 합계 {total}{unit}, {label} {mean}{unit}"
GLANCE_FOCUS_MEAN = "{label} {mean}{unit}"
GLANCE_FOCUS_SIZE_REGIONS = "{label}: {items}"
GLANCE_FOCUS_SIZE_ITEM = "{emd} {value}{unit}"
# 초점의 답은 있는데 전년 대비·순위는 못 낸 때 (까닭이 있는 구획을 가리킴)
GLANCE_FOCUS_NO_TREND = ". 전년 대비와 순위는 내지 못했어요. 까닭은 아래 «{section}»에 있어요."
GLANCE_FOCUS_NO_TREND_DOC = ". 전년 대비와 순위는 내지 못했습니다. 까닭은 아래 «{section}»에 있습니다."
# 고른 초점에 답할 값이 없는 때 (센터 데이터의 규모, 다 덮은 달이 셋보다 적은 시기)
FOCUS_NO_ANSWER = "{name}: 이 계획에서는 답할 값을 낼 수 없어 추세로 답해요"
FOCUS_NO_ANSWER_DOC = "{name}: 이 계획에서는 답할 값을 낼 수 없어 추세로 답합니다"
GLANCE_FOCUS_SEP = ", "
REVIEW_FOCUS = "보고서 초점 (무엇에 먼저 답할까요?)"
REVIEW_FOCUS_HELP = (
    "보고서의 첫 줄과 순서만 달라져요. "
    "전년 대비, 순위, 가장 많은 달, 평일과 주말은 어느 초점이든 모두 계산해요."
)
# 초점 이름(추세·시기·지역 비교·규모)은 모두 받침 없이 끝나 «를»·«는»
REVIEW_FOCUS_BY_AI = "AI가 질문을 보고 «{name}»를 골랐어요. 바꿀 수 있어요."
REVISIT_FOCUS = "보고서 초점 «{name}»는 재방문 코드에 담기지 않아요. 코드로 다시 열면 «추세»로 나와요."
# AI가 한 일을 눈에 보이게 (2026-11-17 사용자: AI를 쓸 때와 안 쓸 때의 차이가 느껴지지 않음)
AI_BADGE = "AI 작성"
AI_BADGE_RULE = "규칙 문장"
AI_CHIP = "AI가 정함"
AI_WORK = "AI가 한 일"
AI_WORK_READ = "질문 읽기"
AI_WORK_SEARCH = "데이터 검색 {n}회"
AI_WORK_ASK = "되묻기 {n}회"
AI_WORK_CHECK = "계획 점검 {n}회"
AI_WORK_FOCUS = "초점 «{name}» 고름"
AI_WORK_EXPLAIN = "결과 설명 씀"
AI_WORK_SEP = " → "
AI_WORK_NOTE = "숫자와 판정은 AI가 아니라 정해진 규칙이 계산했어요."
AI_WORK_DOC = "AI가 한 일(계획 세우기): {steps}. 숫자와 판정은 AI가 아니라 정해진 규칙이 계산했습니다."
GET_FOLDER_NO_CSV = (
    "이 폴더에서 계획에 맞는 CSV를 찾지 못했어요. 조회표대로 받은 파일이 들어 있는지 확인해 주세요."
)
GET_UNKNOWN_HINT = (
    "알아보지 못한 파일이 {n}개 있어요. 아래에서 어떤 데이터인지 알려 주시면, "
    "빠진 달로 표시된 파일이 채워질 수 있어요."
)
FILTER_DROPPED = "데이터를 바꿔서 «일부만 보기» 조건({items})은 뺐어요. 필요하면 아래에서 다시 넣어 주세요."
FILTER_MAX = "조건은 3개까지예요. 뺀 뒤 다시 넣어 주세요."
# 조건에 실제로 잡히는 업종 이름 (업종 표 data/ref/pos_biz.csv 기준. 센터 파일의 값과 같은지는 확인하지 못함)
FILTER_MATCHES = "업종 표에서 이 말이 든 업종: {names}"
FILTER_MATCHES_MORE = "{names} 등 {n}개"
HUB_GAP_CENTER = "센터 «{name}» CSV로는 이 기간을 볼 수 있어요. «계획 고치기»에서 데이터를 바꿔 주세요."
HUB_GAP_NETWORK = (
    "설정에서 «인터넷으로 허브 데이터 보충»을 켜면 허브에서 받아 분석할 수 있어요 (허브 키·하루 한도 필요)."
)
# 허브에서 보충하지 않는 데이터 (중국인 방문인구): 인터넷 보충을 켜라고 하면 틀린 안내
HUB_GAP_FIXED = "이 데이터는 내장 기간 안에서만 볼 수 있어요. 기간을 내장 데이터 안으로 옮겨 주세요."
# 보충을 켰지만 하루 한도를 넘어 받지 못할 때 (2026-11-13)
HUB_GAP_QUOTA = (
    f"허브에서 받기에는 하루 한도를 넘어요. 허브 한도가 늘었다면 설정 «{SETTING_HUB_QUOTA}»에 적은 뒤 "
    "다시 하면 돼요."
)
CARD_TREND = "어떻게 움직였나?"
# 추이 그림의 풀이 (전에는 «추이 (지수)»와 선 색 설명뿐이라 지수가 무엇인지 알 수 없었음, 2026-11-13)
TREND_TITLE = "{metric} 추이"
TREND_NOTE_TARGET = "진한 선은 대상 지역({target})이에요."
TREND_NOTE_COMPARE = " 옅은 선은 비교 지역 {n}곳의 평균이에요."
TREND_NOTE_EVENT = " 노란 띠는 사건 기간({start}~{end})이에요."
TREND_NOTE_INDEX = (
    "세로축은 실제 값이 아니라 지수예요. 조회 기간의 평균을 100으로 놓은 값이고, "
    "가로 점선이 그 평균이에요. 점선보다 위면 평소보다 많았던 때예요."
)
# 보는 기간이 짧은 현황(월 단위 한 달 등): 점 하나로는 추이가 안 보여 앞 자료까지 함께 그림 (2026-11-16)
TREND_NOTE_VIEW = " 보는 기간이 짧아 그 앞 자료까지 함께 그렸어요. 노란 띠가 보는 기간({start}~{end})이에요."
TREND_NOTE_INDEX_WIDE = (
    "세로축은 실제 값이 아니라 지수예요. 그린 기간 전체의 평균을 100으로 놓은 값이고, "
    "가로 점선이 그 평균이에요. 점선보다 위면 평소보다 많았던 때예요."
)
TREND_NOTE_INDEX_BOTH = " 지역마다 규모가 달라, 선마다 자기 평균을 100으로 맞춰 겹쳐 그렸어요."
# 한 사건의 효과 판정(일 단위) 그림: 판정이 잰 것을 그대로 (2026-11-13)
TREND_NOTE_PATH = (
    "위 그림: 두 선 모두 사건 직전 8주의 평균을 100으로 놓았어요. 사건 전에는 비슷하게 가다가 "
    "노란 띠에서 벌어진 만큼이 효과예요."
)
TREND_NOTE_GAP = (
    "아래 그림: 대상 지역이 비교 지역보다 몇 % 많았는지 그렸어요 (요일을 맞춰 잼). 0이면 차이가 없고, "
    "노란 띠 안의 평균이 위 결론의 숫자예요."
)
TREND_NOTE_FILE = "화면에서만 보이는 그림이고, 파일은 «보고서 만들기»에서 반출 점검을 거쳐 만들어요."
# 지역이 여럿인 현황의 추이 그림: 지역마다 선 하나 (2026-11-16). 지수는 지역마다 자기 평균이 100이라
# 선의 높낮이로는 지역의 크기를 비교할 수 없음을 알림 (크기는 순위로)
TREND_NOTE_REGIONS = "선 하나가 지역 하나예요 ({target}). 어느 색이 어느 지역인지는 그림 위에 적혀 있어요."
TREND_NOTE_REGIONS_INDEX = (
    "세로축은 실제 값이 아니라 지수예요. 지역마다 자기 조회 기간 평균을 100으로 놓은 값이고, "
    "가로 점선이 그 평균이에요. 점선보다 위면 그 지역의 평소보다 많았던 때예요."
)
TREND_NOTE_REGIONS_INDEX_WIDE = (
    "세로축은 실제 값이 아니라 지수예요. 지역마다 그린 기간 전체의 자기 평균을 100으로 놓은 값이고, "
    "가로 점선이 그 평균이에요. 점선보다 위면 그 지역의 평소보다 많았던 때예요."
)
TREND_REGIONS_SIZE = (
    "지역마다 자기 평균을 100으로 놓았기 때문에 선의 높낮이로 지역의 크기를 비교할 수 없어요. "
    "크기는 아래 순위로 비교해 주세요."
)
TREND_REGIONS_SIZE_DOC = (
    "추이 그림의 지수는 지역마다 자기 평균을 100으로 놓은 값이라 "
    "선의 높낮이로 지역의 크기를 비교할 수 없습니다. 크기는 순위로 비교합니다."
)
CARD_FILES = "만든 파일"
FILE_OPEN = "열기"
FOLDER_OPEN = "폴더 열기"
FILE_KIND = {
    "report": "보고서 (Word)",
    "report.pdf": "보고서 (PDF, Word가 없을 때)",
    "fig_event": "사건 앞뒤를 비교한 그림",
    "fig_index": "기간 안의 흐름을 그린 그림",
    "fig_level": "값을 그대로 그린 그림",
    "fig_placebo": "가짜 사건과 비교한 그림",
    "tbl_yoy": "전년 대비 표",
    "tbl_month": "월별 표",
    "tbl_month_2": "월별 표 (이어서)",
    "tbl_month_3": "월별 표 (이어서)",
    "tbl_month_4": "월별 표 (이어서)",
    "tbl_dow": "요일별 표",
    "tbl_regions": "지역 비교 표",
    "export_reason": "반출 신청 문안",
    "run": "실행 기록",
}
CARD_LEAVE = "센터를 떠나기 전에"
LEAVE_NOTE = (
    "반출 신청을 마쳤다면 이 PC에 남은 결과를 지워 주세요. 오름은 보고서·그림을 이 PC의 오름 폴더(runs)에만 "
    "만들고, 지우면 남지 않아요. 다음에는 재방문 코드로 같은 분석을 다시 할 수 있어요."
)
LEAVE_CSV = "센터에서 내려받은 CSV 폴더({path})는 오름이 지우지 않아요. 탐색기에서 직접 지워 주세요."
LEAVE_CONFIRM = "반출 신청을 마쳤고, 이번 결과 파일을 지워도 돼요"
LEAVE_GO = "이번 결과 지우기"
LEAVE_DONE = "이번 결과 파일 {n}개를 지웠어요."
# «지난 결과»는 분석만 한 것도 남는 것처럼 읽혀 헷갈렸음. 실제로는 보고서를 만든 것만 남음 (2026-11-10)
# 목록 단추는 «계획 다시 보기» 하나 (2026-11-11 사용자 시험:
# «보고서 열기»는 따로 필요 없음, 두 칸이면 글자가 잘림)
PAST_RUNS = "만든 보고서 ({n})"
PAST_PLAN = "계획 다시 보기"
PAST_RUNS_MORE = "최근 {n}건만 보여요. 앞에 만든 것은 재방문 코드로 다시 열 수 있고, 파일은 그대로 있어요."
APP_LOADING = (
    "오름을 불러오고 있어요… PC 사양에 따라 처음 실행할 때는 최대 3분까지 걸릴 수 있어요. "
    "«오름 서버» 창을 닫지 말고 기다려 주세요."
)
CARD_ROBUST = "다르게 해 봐도 같은가?"
ROBUST_DETAIL = "바꿔 본 조건과 판정"
ROBUST_COL_HOW = "바꾼 것"
ROBUST_COL_VERDICT = "판정"
ROBUST_COL_EFFECT = "달라진 폭"
ROBUST_NONE = "계산 못 함"
REVISIT_EMPTY = "재방문 코드를 적어 주세요 (16자, 예: XXXX-XXXX-XXXX-XXXX)"
SETTING_KEY_EMPTY = "키를 붙여 넣은 뒤 «키 저장»을 눌러 주세요."
SETTING_KEY_WRONG = "이 칸에 넣는 키가 아닌 것 같아 저장하지 않았어요. 어느 칸의 키인지 확인해 주세요."
ASK_EMPTY = "궁금한 것을 먼저 적어 주세요."
ASK_EXAMPLES_LABEL = "추천:"
FILTER_EMPTY = "포함할 말을 적어 주세요."
GET_FOLDER_EMPTY = "센터에서 받은 CSV를 모은 폴더 경로를 적어 주세요."

# 화면 점검(2026-11-05 저녁)에서 고친 문구
FORM_TAG_READY = "[바로 분석]"
FORM_TAG_CENTER = "[센터 CSV]"
FORM_WHERE_BY_KIND = {
    "single": "어느 지역인가요? (읍면동 1곳)",
    "multi": "어느 지역인가요? (읍면동 2~4곳)",
    "staggered": "어느 지역인가요? (읍면동 2~4곳)",
    "status": "어느 지역인가요? (읍면동, 최대 4곳)",
}
FORM_NEED_NET = " (인터넷 보충 필요: 내장 데이터에 예년 자료 없음)"
FORM_RANGE = (
    "내장 데이터 {start} ~ {end} 안에서 고를 수 있어요. "
    "그 밖의 날짜는 사이드바 «인터넷으로 허브 데이터 보충»을 켜면 고를 수 있어요."
)
FORM_NEED_PAST = " (내장 데이터에 예년 자료가 있는 기간만)"
FORM_RANGE_FIXED = "내장 데이터 {start} ~ {end} 안에서 고를 수 있어요."
FORM_RANGE_HOLE = " {start} ~ {end}은 허브에 자료가 없어 비어 있어요."
FORM_RANGE_EFFECT = " 효과 판정은 사건 시작이 {effect_from} 이후여야 해요 (사건 전 {days}일과 비교)."
FORM_MONTHLY = "월 단위 데이터예요. 고른 날짜가 든 달 전체로 봐요."
FORM_STAGGER_NOTE = "지역마다 사업을 시작한 날을 적어 주세요 (서로 달라야 해요). 종료일은 모두 같아요."
FORM_STAGGER_EMPTY = "{region} 시작일을 적어 주세요"
FORM_END_ONLY = "종료일 (모든 지역 같음)"
FORM_PICK = "고르세요"
ASK_FORM_NOTE = (
    "AI에 연결되지 않아 아래 입력 폼으로 분석해요. 위에 적은 질문은 보고서 제목으로만 쓰고, "
    "«추천»을 누르면 그 사례가 폼에 채워져요."
)
# AI가 켜져 있는데 «계획 고치기»로 폼에 온 때 («AI가 꺼져 있어»로 잘못 나왔음, 2026-11-10 패키지 점검 ④)
ASK_EDIT_NOTE = (
    "아래 입력 폼에서 계획을 직접 고치는 중이에요. 위에 적은 질문은 보고서 제목으로 쓰고, "
    "«추천»을 누르면 그 사례가 폼에 채워져요."
)
FORM_EXAMPLES = {
    "방어축제": "2024.11.28~12.1 대정읍 방어축제 뒤 방문객이 늘었나",
    "연동 외국인 관광객": "연동 외국인 관광객 2026년 7월~8월 추이",
    "애월 추석 연휴": "2024.9.14~18 추석 연휴에 애월읍 방문객이 늘었나",
    "성산읍 방문 현황": "성산읍 방문인구 2026년 상반기 추이",
    "애월 외식업 현황": "애월읍 외식업 매출 2025년 상반기 추이",
}
CARD_PLAN_WHEN_EFFECT = "사건 기간"
CARD_PLAN_WHEN_STATUS = "보는 기간"
PLAN_RANGE = "비교에 쓰는 앞 기간까지 포함한 데이터 기간: {start} ~ {end}"
# 제주 전체 이례성: 보는 기간과 예년 같은 기간만 씀 (그 사이는 받지 않음, 2026-11-13)
PLAN_WINDOWS = "비교에 쓰는 데이터 기간 (해마다 같은 기간만): {spans}"
BACK_TO_PLAN = "← 계획 확인으로"
PAST_CODE = "재방문 코드 {code}"
# 앞 사람이 만든 보고서가 다음 사람 사이드바에 보이지 않게, 그 화면에서 만든 것만 목록에 두고
# 전 기록은 첫 화면에서 묻습니다 (2026-11-10)
OLD_RUNS_TITLE = "전에 만든 보고서가 남아 있어요"  # 오른쪽 아래 알림창의 제목
# 처음에는 한 줄로만 뜨고 «자세히»를 눌러야 펼쳐짐: 펼친 상자가 질문 칸과 날짜 칸을 덮었음 (2026-11-16)
OLD_RUNS_MINI = "전에 만든 보고서 {n}건이 남아 있어요"
OLD_RUNS_MORE = "자세히"
OLD_RUNS_LESS = "접기"
OLD_RUNS_NOTE = (
    "이 PC에 전에 만든 보고서 {n}건이 남아 있어요 (마지막 {last:%m-%d %H:%M}). "
    "다른 사람이 만든 것일 수 있어 "
    "목록에는 보이지 않아요. 반출 신청을 마쳤거나 내 것이 아니면 지워 주세요. 내 것이라 남겨 두려면 "
    "«그대로 두기»를 누르세요. 파일은 오름 폴더의 runs 폴더에 있어요."
)
OLD_RUNS_OK = "반출 신청을 마쳤거나 내 것이 아니에요 (지우면 되돌릴 수 없어요)"
OLD_RUNS_GO = "전에 만든 보고서 지우기"
OLD_RUNS_KEEP = "그대로 두기"
OLD_RUNS_DONE = "전에 만든 보고서 {n}건(파일 {files}개)을 지웠어요."


# 계획 점검 코드의 화면용 짧은 이름 («Agent 기록»).
# 예전엔 «COMMERCIAL_R» 같은 코드가 그대로 보였음 (2026-11-09).
# 새 코드를 schema.plan.ProblemCode에 넣으면 여기에도 넣어야 함 (test_messages가 확인).
PROBLEM_LABEL = {
    "UNKNOWN_DATASET": "데이터·지표 확인",
    "UNKNOWN_EMD": "지역 이름 확인",
    "DATE_AMBIGUOUS": "날짜가 모호함",
    "DATE_OUT_OF_RANGE": "자료 기간 밖",
    "EVENT_TOO_LONG": "사건 기간이 너무 김",
    "PER_EMD_ONLY": "읍면동별로만 받는 데이터",
    "NO_COUNT_PAIR": "건수 칸 없음",
    "ISLANDWIDE": "제주 전체 분석 조건",
    "ANOMALY_SHORT": "비교할 앞 기간 부족",
    "TOO_MANY_FILES": "받을 파일이 너무 많음",
    "RAIN_MISSING": "강수 자료 없음",
    "HUB_QUOTA": "허브 호출 한도",
    "COMMERCIAL_R": "영리 목적 반출 제한",
    "FILTER_COLUMN": "조건으로 쓸 수 없는 칸",
    "FILTER_REGION": "지역 칸으로 좁힘",
    "FILTER_WORD": "업종 표에 없는 말",
    "NOT_REGIONAL": "읍면동끼리 비교할 수 없는 데이터",
    "HUB_OFFLINE": "인터넷 보충 꺼짐",
    "VERSION_JOIN": "판을 이어 붙임",
    "MONTHLY_ROUNDED": "달 단위로 묶음",
    "MONTHLY_SHORT_EVENT": "달 단위에 묻히는 짧은 행사",
    "SAID_DATE": "말한 날짜와 다름",
    "SAID_REGION": "말하지 않은 지역",
    "SAID_DAYS": "행사 날짜 확인 필요",
    "SAID_EVENT": "행사표 날짜와 다름",
    "DATA_HOLE": "허브에 자료가 없는 기간",
    "STEADY_METRIC": "효과를 보기에 맞지 않는 지표",
}
LOG_CHECK_PASS = "통과"
LOG_CHECK_FIX = "고칠 것 있음"
LOG_CHECK_WARN = "주의"


def check_log(problems) -> str:
    """«통과», «고칠 것 있음 (날짜 확인 필요), 주의 (영리 목적 반출 제한)»처럼."""

    def names(sev: str) -> str:
        return ", ".join(
            dict.fromkeys(PROBLEM_LABEL.get(p.code, p.code) for p in problems if p.severity == sev)
        )

    err, warn = names("error"), names("warn")
    head = f"{LOG_CHECK_FIX} ({err})" if err else LOG_CHECK_PASS
    return head + (f", {LOG_CHECK_WARN} ({warn})" if warn else "")
