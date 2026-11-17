"""센터 데이터 명세서(시트별 TSV)와 허브 데이터 정의로 명세 사전 spec_dict.json을 만듭니다.

- 센터: 데이터 목록(v12, 2026.1.28)의 71종. 원본 명세서 xlsx를 시트별 TSV로 풀어 둔 폴더를 읽습니다.
  명세서는 센터가 공개한 문서라 칼럼 정의만 사전에 담고, 데이터 값은 담지 않습니다.
- 허브: 오름이 쓰는 3종(583 유동인구, 613 정류소별 이용자, 612 정류소 정보)을 아래 HUB에 직접 적습니다.

칼럼 역할(role)·지역 단위·주기·등급은 칼럼 이름과 명세 문구로 정하고, 결과는 SpecDataset 스키마로 검사합니다.
같은 입력이면 같은 파일이 나오도록 키 순서를 고정합니다.

사용 예:
    uv run python scripts/build_spec_dict.py --src refdata/center-spec-tsv
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oreum.config import SPEC_DICT_PATH  # noqa: E402
from oreum.schema import SpecDataset  # noqa: E402
from oreum.spec import METRIC_NAMES  # noqa: E402

VERSION = "center-v12-2026-01-28"  # 센터 데이터 목록 판

# 시트 순서 → 데이터 번호. 33·34번 시트는 참고표(업종·메뉴 코드표)라 데이터가 아닙니다.
SHEET_GROUPS = [(1, 32, "1", 1), (35, 42, "2", 1), (43, 52, "3", 1), (53, 67, "4", 1), (68, 73, "5", 1)]

# 칼럼 이름 → 지역 칼럼 우선순위와 지역 단위
# 격자가 있으면 법정동 칼럼이 함께 있어도 가장 작은 단위인 격자로 봅니다 (반출 규칙 G5).
REGION_COLS = [
    ("grid", "grid"), ("grid_500", "grid"), ("grid_500m", "grid"), ("grid_1km", "grid"),
    ("emd_cd", "emd"), ("emd_nm", "emd"), ("emd", "emd"), ("emd_name", "emd"), ("address_emd", "emd"),
    ("bjd_cd", "bjd"), ("bjd", "bjd"), ("bjd_nm", "bjd"),
    ("bus_station_id", "station"), ("observatory_code", "observatory"),
]  # fmt: skip
IGNORE_COLS = {"pt_year", "pt_month", "serial_number", "recode_num"}
# 지역 칼럼이 아닌 지역 칸 → region_attr (좁히기에 쓰지 않음). 예전엔 dim이라 좁히기 목록마다 따로 빼야 했음
REGION_ATTR_COLS = {
    "city", "city_cd", "city_nm", "city_name", "area_type", "dstrct_se", "sido", "gungu", "province",
    "zip_code", "emd_cd", "emd_nm", "emd", "emd_name", "address_emd", "bjd_cd", "bjd", "bjd_nm",
}  # fmt: skip
# 숫자지만 지표가 아닌 칼럼 (좌표·고도·코드)
NOT_METRIC_RE = re.compile(r"(latitude|longitude|altitude|_cd|_id|_code|_no|_num|_date|_year)$")
DATE_COLS = {"base_date": "D", "base_ymd": "D", "base_year_month": "M"}
COUNT_RE = re.compile(r"(^|_)(cnt|count)$")
AMOUNT_RE = re.compile(r"(amt|amount|cost|supplyprice_tot)$")
NUMERIC_TYPES = {"INT", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL"}
# 금액의 짝이 되는 건수 칼럼 (앞에 있을수록 먼저)
COUNT_PAIR_PREF = ["use_cnt", "usage_count", "store_sale_cnt", "sale_count", "cnt", "count"]

# 데이터 묶음별 지표 이름과 검색어. 데이터 번호 접두어로 고릅니다.
FAMILIES = [
    ("1-0[1-9]|1-1[0-6]|1-3[01]", "card", ["카드", "소비", "매출", "이용금액", "업종", "상권"]),
    ("1-17", "store", ["매장", "점포", "업종"]),
    ("1-(1[89]|2\\d)", "pos", ["외식업", "식당", "음식점", "포스", "매출", "메뉴"]),
    ("1-32", "local_currency", ["탐나는전", "지역화폐", "소비", "결제"]),
    ("2-", "firm", ["기업", "회사", "재무", "거래처"]),
    ("3-0[1-6]", "bus", ["버스", "대중교통", "승차", "하차", "정류소", "노선"]),
    ("3-(0[7-9]|10)", "road", ["도로", "교통량", "속도", "차량"]),
    ("4-0[1-6]", "wifi", ["와이파이", "무선인터넷", "접속"]),
    ("4-(0[7-9]|1\\d)", "pop", ["유동인구", "방문인구", "거주인구", "근무인구", "인구"]),
    ("5-0[12]", "weather", ["날씨", "강수량", "기온", "관측소"]),
    ("5-0[3-6]", "waste", ["쓰레기", "폐기물", "배출량", "종량제"]),
]
# 칼럼 → 지표 이름 (묶음별로 통일). 읽는 쪽(oreum.spec.metric_column)과 같은 표를 씁니다.

# 끝 달 표: 명세서 설명에는 끝이 적혀 있지 않지만(«~»로 열려 있음) 센터 조회 화면에서 확인한 마지막 달.
# (데이터 번호 정규식, 끝 달 YYYY-MM, 확인한 근거). 설명에서 읽은 끝 달(available_to)보다 먼저 봅니다.
# 다른 데이터의 끝 달을 알게 되면 여기에 한 줄을 더하고 이 스크립트를 다시 돌립니다 (--src 명세 TSV 폴더).
# 확인하지 않은 끝 달은 넣지 않습니다: 틀리면 있는 달을 «자료 기간 밖»이라고 막습니다.
KNOWN_END = [
    # 포스 계열(나이스지니데이터, 같은 원천) 12종: 조회 화면 «외식업 포스 이용 현황» 검색기간 201811~202510
    ("1-(1[89]|2\\d)", "2025-10", "센터 조회 화면 캡처 2026-11-16"),
]

# 허브 데이터 (오름이 쓰는 것만). 칼럼은 허브 Open API 응답 필드 그대로.
HUB = [
    {
        "id": "hub:583",
        "name_ko": "읍면동 단위 내국인 유동인구",
        "provider": "제주데이터허브",
        "period": "D",
        "available_from": "2019-01",
        "region_level": "emd",
        "keywords": ["유동인구", "방문인구", "거주인구", "근무인구", "인구", "방문객", "읍면동", "내장"],
        "columns": [
            ("baseDate", "기준일자", "STRING", "date", "YYYYMMDD"),
            ("city", "시군구", "STRING", "region_attr", None),
            ("emd", "행정동", "STRING", "region", None),
            ("gender", "성별", "STRING", "dim", None),
            ("ageGroup", "연령대", "STRING", "dim", None),
            ("resdPop", "거주인구", "DOUBLE", "value", None),
            ("workPop", "근무인구", "DOUBLE", "value", None),
            ("visitPop", "방문인구", "DOUBLE", "value", None),
        ],
        "metrics": ["pop_visit", "pop_resident", "pop_worker"],
    },
    {
        "id": "hub:613",
        "name_ko": "일일 정류소별 버스 이용자 정보",
        "provider": "제주데이터허브",
        "period": "D",
        "available_from": None,
        "region_level": "station",
        "keywords": ["버스", "대중교통", "승차", "정류소", "이용자", "교통"],
        "columns": [
            ("baseDate", "기준일자", "STRING", "date", "YYYYMMDD"),
            ("stationId", "정류소 아이디", "STRING", "region", None),
            ("stationName", "정류소명", "STRING", "dim", None),
            ("moveType", "승하차 구분", "STRING", "dim", None),
            ("priceType", "요금 구분", "STRING", "dim", None),
            ("payType", "결제 구분", "STRING", "dim", None),
            ("userCount", "이용자 수", "INT", "count", None),
        ],
        "metrics": ["bus_users"],
    },
    {
        "id": "hub:612",
        "name_ko": "버스 정류소 정보",
        "provider": "제주데이터허브",
        "period": "D",
        "available_from": None,
        "region_level": "station",
        "keywords": ["버스", "정류소", "위치", "좌표", "주소"],
        "columns": [
            ("stationId", "정류소 아이디", "STRING", "region", None),
            ("stationName", "정류소명", "STRING", "dim", None),
            ("stationAddress", "정류소 주소", "STRING", "dim", None),
            ("longitude", "경도", "DOUBLE", "dim", None),
            ("latitude", "위도", "DOUBLE", "dim", None),
        ],
        "metrics": [],
    },
]

# 나중에 더한 허브 데이터. 재방문 코드가 명세 사전의 순번으로 데이터를 적으므로(oreum.report.revisit),
# 앞에 끼우면 이미 나간 코드가 다른 데이터로 풀립니다. 새 데이터는 늘 맨 뒤에 붙입니다 (2026-11-16)
HUB_LATER = [
    {
        # 국가 10종 가운데 중국만 내장 (oreum.data.bundle.CN_FILE). 그래서 지표 이름도 «중국인 방문인구»
        # 찾는 말에서 «외국인»은 뺌: hub:589-all이 생긴 뒤로 «외국인 관광객»은 그쪽이 먼저 (2026-11-17)
        "id": "hub:589",
        "name_ko": "읍면동 단위 외국인 단기체류 유동인구 (중국)",
        "provider": "제주데이터허브",
        "period": "D",
        "available_from": "2018-01",
        "region_level": "emd",
        "keywords": [
            "중국인",
            "중국",
            "관광객",
            "유커",
            "단기체류",
            "유동인구",
            "방문인구",
            "내장",
        ],
        "columns": [
            ("baseDate", "기준일자", "STRING", "date", "YYYYMMDD"),
            ("nationality", "국가", "STRING", "dim", None),
            ("city", "시군구", "STRING", "region_attr", None),
            ("emd", "행정동", "STRING", "region", None),
            ("visitPop", "중국인 방문인구", "DOUBLE", "value", None),
        ],
        "metrics": ["pop_visit_cn"],
    },
    {
        # 같은 589를 국가를 고르지 않고 받아 국가 10종을 더한 것 (oreum.data.bundle.FOREIGN, 2026-11-17).
        # 한 데이터의 한 칼럼이 두 지표가 될 수 없어 id를 따로 둠. 중국만 받은 hub:589는 그대로
        "id": "hub:589-all",
        "name_ko": "읍면동 단위 외국인 단기체류 유동인구",
        "provider": "제주데이터허브",
        "period": "D",
        "available_from": "2018-01",
        "region_level": "emd",
        "keywords": [
            "외국인",
            "외국인 관광객",
            "해외",
            "인바운드",
            "관광객",
            "단기체류",
            "유동인구",
            "방문인구",
            "내장",
        ],
        "columns": [
            ("baseDate", "기준일자", "STRING", "date", "YYYYMMDD"),
            ("nationality", "국가", "STRING", "dim", None),
            ("city", "시군구", "STRING", "region_attr", None),
            ("emd", "행정동", "STRING", "region", None),
            ("visitPop", "단기체류 외국인 방문인구", "DOUBLE", "value", None),
        ],
        "metrics": ["pop_visit_fs"],
    },
    {
        # 장기체류 외국인 가운데 거주인구만 내장 (oreum.data.bundle.FOREIGN, 2026-11-17). 근무·방문인구 칼럼은
        # 적지 않음: 값 칼럼으로 적으면 내국인 지표(pop_worker·pop_visit)로 읽혀 폼에 없는 지표가 뜸
        "id": "hub:590",
        "name_ko": "읍면동 단위 외국인 장기체류 유동인구",
        "provider": "제주데이터허브",
        "period": "D",
        "available_from": "2017-11",
        "region_level": "emd",
        "keywords": [
            "외국인 주민",
            "거주 외국인",
            "외국인 거주",
            "이주민",
            "장기체류",
            "유동인구",
            "거주인구",
            "내장",
        ],
        "columns": [
            ("baseDate", "기준일자", "STRING", "date", "YYYYMMDD"),
            ("nationality", "국가", "STRING", "dim", None),
            ("city", "시군구", "STRING", "region_attr", None),
            ("emd", "행정동", "STRING", "region", None),
            ("resdPop", "장기체류 외국인 거주인구", "DOUBLE", "value", None),
        ],
        "metrics": ["pop_resident_fl"],
    },
]


def _cells(row: list[str]) -> list[str]:
    return [c.strip() for c in row]


def parse_sheet(path: Path) -> dict:
    """명세서 시트 하나 → 데이터명·설명·반출·제공처·칼럼 목록."""
    rows = [_cells(r) for r in csv.reader(path.open(encoding="utf-8"), delimiter="\t")]
    info: dict = {"columns": []}
    inside = False
    for c in rows:
        if not any(c):
            if info["columns"]:
                inside = False
            continue
        head = c[0]
        if head == "데이터명(한글)":
            info["name_ko"] = next(x for x in c[1:] if x).rstrip("]")
        elif head == "설명":
            info["desc"] = next((x for x in c[1:] if x), "")
        elif head == "등록일자":
            info["exportable"] = "반출 가능" in " ".join(c)
            info["provider"] = c[c.index("제공처") + 1] if "제공처" in c else None
        elif head == "No" and len(c) > 1 and ("컬럼" in c[1] or "Column" in c[1]):
            inside = True
        elif inside and re.fullmatch(r"\d+", head):
            info["columns"].append(
                {"en": c[1], "ko": c[2], "type": c[3].upper(), "example": c[4], "note": c[6]}
            )
        elif inside:
            inside = False
    if not info["columns"]:
        raise ValueError(f"{path.name}: 칼럼 표를 찾지 못했습니다")
    return info


def sheet_ids() -> dict[int, str]:
    out = {}
    for first, last, cat, start in SHEET_GROUPS:
        for i, sheet in enumerate(range(first, last + 1), start=start):
            out[sheet] = f"{cat}-{i:02d}"
    return out


def family(num: str) -> tuple[str | None, list[str]]:
    for pat, name, words in FAMILIES:
        if re.match(pat, num):
            return name, words
    return None, []


def available_from(desc: str) -> str | None:
    """설명의 «기간: 2025년 5월 ~» / «2025. 05. 01 ~» → 2025-05 (여러 개면 가장 이른 것)."""
    found = (
        re.findall(r"(20\d\d)\s*[년.]\s*(\d{1,2})\s*월?", desc.split("기간", 1)[1]) if "기간" in desc else []
    )
    found += re.findall(r"(20\d\d)년\s*(\d{1,2})월\s*\d{1,2}일부터", desc)
    if not found:
        return None
    y, m = min((int(y), int(m)) for y, m in found)
    return f"{y}-{m:02d}"


_YM = r"(20\d\d)\s*[년.]\s*(\d{1,2})"


def _periods(desc: str) -> list[str]:
    """설명의 «기간:» 구절 전부. 4-10처럼 제공처가 바뀐 데이터는 구절이 둘입니다 (KT 기간, SKT 기간)."""
    return [part.split(" - ", 1)[0] for part in desc.split("기간")[1:]]


def available_to(desc: str) -> str | None:
    """마지막 달. «현재»가 든 구절이 하나라도 있거나 «기간»이 없으면 None (계속 갱신).

    - «2016년 9월부터 2018년 12월까지» → 2018-12
    - «2017. 01. 01 ~ 2022.06.30 (KT) / 2022. 07. 01 ~ 2025.04.30 (SKT)» → 2025-04 (구절 중 가장 늦은 끝)
    - «2019년 12월 31일 기준» (한 시점 자료) → 2019-12
    예전엔 «까지»가 있는 표기만 읽어 «~ 2025.04.30»을 놓쳤고, 끝난 v01을 계속 갱신으로 알았음 (2026-11-09).
    """
    periods = _periods(desc)
    if not periods or any("현재" in p for p in periods):
        return None
    ends = []
    for p in periods:
        tail = re.split(r"~|부터", p, maxsplit=1)
        found = re.findall(_YM, tail[-1])
        if found:
            ends.append(max((int(y), int(m)) for y, m in found))
    if not ends:
        return None
    y, m = max(ends)
    return f"{y}-{m:02d}"


def known_end(num: str) -> str | None:
    """끝 달 표(KNOWN_END)에 있는 데이터면 그 끝 달."""
    return next((end for pat, end, _why in KNOWN_END if re.fullmatch(pat, num)), None)


def date_format(example: str) -> str | None:
    digits = re.sub(r"\D", "", example.split(",")[0])
    return {8: "YYYYMMDD", 6: "YYYYMM"}.get(len(digits))


def roles(cols: list[dict], fam: str | None) -> tuple[list[dict], str, str]:
    """칼럼마다 role을 정하고 (칼럼, 주기, 지역 단위)를 돌려줍니다."""
    names = [c["en"] for c in cols]
    region_col, level = next(((n, lv) for n, lv in REGION_COLS if n in names), (None, "none"))
    date_col = next((n for n in DATE_COLS if n in names), None)
    period = DATE_COLS[date_col] if date_col else "D"
    counts = [n for n in names if COUNT_RE.search(n) and "pop" not in n]
    pair = next((p for p in COUNT_PAIR_PREF if p in counts), None)
    pair = pair or next((n for n in counts if n.endswith("use_cnt")), None)
    out = []
    for c in cols:
        n, t = c["en"], c["type"]
        col = {"en": n, "ko": c["ko"], "type": t}
        if n in IGNORE_COLS:
            col["role"] = "ignore"
        elif n == date_col:
            col["role"] = "date"
            col["format"] = date_format(c["example"]) or ("YYYYMMDD" if period == "D" else "YYYYMM")
        elif n == region_col:
            col["role"] = "region"
        elif n in REGION_ATTR_COLS:
            col["role"] = "region_attr"
        elif n in counts:
            col["role"] = "count"
        elif AMOUNT_RE.search(n) and pair:
            # 명세서에 금액이 STRING으로 적힌 시트도 있어 형식은 보지 않습니다.
            col["role"] = "amount"
            col["count_pair"] = pair
        elif "pop_cnt" in n or (t in NUMERIC_TYPES and not NOT_METRIC_RE.search(n)):
            col["role"] = "value"
        else:
            col["role"] = "dim"
        out.append(col)
    return out, period, level


def center_dataset(num: str, sheet: dict) -> dict:
    fam, words = family(num)
    cols, period, level = roles(sheet["columns"], fam)
    names = METRIC_NAMES.get(fam or "", {})
    metrics = sorted({names.get(c["en"], c["en"]) for c in cols if c["role"] in ("count", "amount", "value")})
    return {
        "id": f"center:{num}",
        "name_ko": sheet["name_ko"],
        "source": "center",
        "grade": "O" if sheet["exportable"] else "R",
        "provider": sheet.get("provider"),
        "period": period,
        "available_from": available_from(sheet.get("desc", "")),
        "available_to": known_end(num) or available_to(sheet.get("desc", "")),
        "region_level": level,
        # 데이콘 답변(2026-11-05): 읍면동을 고르지 않으면 전체 읍면동이 한 파일로, 기간은 한 번에 한 달
        "whole_region_one_file": True,
        "keywords": words,
        "description": re.sub(r"\s+", " ", sheet.get("desc", "")).strip(),
        "columns": cols,
        "metrics": metrics,
        "fingerprint": [c["en"] for c in cols if c["role"] != "ignore"],
    }


def hub_dataset(h: dict) -> dict:
    cols = []
    for en, ko, t, role, fmt in h["columns"]:
        col = {"en": en, "ko": ko, "type": t, "role": role}
        if fmt:
            col["format"] = fmt
        cols.append(col)
    return {
        "id": h["id"],
        "name_ko": h["name_ko"],
        "source": "hub",
        "grade": "O",
        "provider": h["provider"],
        "period": h["period"],
        "available_from": h["available_from"],
        "available_to": None,
        "region_level": h["region_level"],
        "whole_region_one_file": True,
        "keywords": h["keywords"],
        "description": "",
        "columns": cols,
        "metrics": h["metrics"],
        "fingerprint": [c["en"] for c in cols],
    }


def build(src: Path) -> list[dict]:
    ids = sheet_ids()
    found = {int(p.stem): p for p in src.glob("*.tsv") if p.stem.isdigit()}
    missing = sorted(set(ids) - set(found))
    if missing:
        raise SystemExit(f"명세 시트가 없습니다: {missing}")
    out = [hub_dataset(h) for h in HUB]
    out += [center_dataset(ids[s], parse_sheet(found[s])) for s in sorted(ids)]
    out += [hub_dataset(h) for h in HUB_LATER]
    for d in out:
        SpecDataset.model_validate(d)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, default=ROOT / "refdata" / "center-spec-tsv")
    ap.add_argument("--out", type=Path, default=SPEC_DICT_PATH)
    args = ap.parse_args()
    datasets = build(args.src)
    args.out.write_text(dumps(datasets), encoding="utf-8", newline="\n")
    print(f"{args.out.name}: {len(datasets)}종 저장")


def dumps(datasets: list[dict]) -> str:
    """사람이 diff로 읽기 쉽게: 데이터마다 필드 한 줄씩, 칼럼은 한 줄에 하나."""

    def one(v: object) -> str:
        return json.dumps(v, ensure_ascii=False)

    out = ["{", f' "version": {one(VERSION)},', ' "datasets": [']
    for i, d in enumerate(datasets):
        out.append("  {")
        items = list(d.items())
        for j, (k, v) in enumerate(items):
            end = "," if j < len(items) - 1 else ""
            if k == "columns":
                cols = ",\n".join(f"    {one(c)}" for c in v)
                out.append(f'   "columns": [\n{cols}\n   ]{end}')
            else:
                out.append(f"   {one(k)}: {one(v)}{end}")
        out.append("  }" + ("," if i < len(datasets) - 1 else ""))
    out += [" ]", "}"]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
