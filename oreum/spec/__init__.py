"""명세 사전(spec_dict) 로드와 search_spec.

검색은 임베딩 없이 키워드 + 동의어 + 한글 2글자 조각(bigram)으로 합니다 (노션 «데이터 수집 전략» 검색 절).
대상이 74종뿐이고, 같은 질문에 늘 같은 순위가 나와야(재현성) 하며, 오프라인에서 돌아야 하기 때문입니다.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from oreum.config import SPEC_DICT_PATH
from oreum.data import refs
from oreum.schema import SpecDataset, SpecHit
from oreum.schema.common import RegionLevel, Source

# 칼럼 → 지표 이름 (묶음별로 통일). scripts/build_spec_dict.py가 사전을 만들 때와
# metric_column이 지표에서 칼럼을 되찾을 때 같은 표를 씁니다. 지표 이름 앞부분(card_·pos_ …)이 묶음입니다.
METRIC_NAMES = {
    "pop": {
        "visit_pop_cnt": "pop_visit", "resd_pop_cnt": "pop_resident", "work_pop_cnt": "pop_worker",
        "visitPop": "pop_visit", "resdPop": "pop_resident", "workPop": "pop_worker",  # 허브 583
    },
    "card": {
        "use_amt": "card_amt", "usage_amount": "card_amt", "usage_cost": "card_amt",
        "use_cnt": "card_cnt", "usage_count": "card_cnt", "user_cnt": "card_user", "user_count": "card_user",
    },
    "pos": {
        "sale_amt": "pos_amt", "use_amt": "pos_amt", "store_sale_amt": "pos_amt",
        "use_cnt": "pos_cnt", "store_sale_cnt": "pos_cnt", "user_cnt": "pos_user",
    },
    "bus": {"user_count": "bus_users", "userCount": "bus_users"},  # userCount: 허브 613
    "weather": {"daily_rainfall": "rain_mm", "average_temperature": "temp_avg"},
}  # fmt: skip

# 같은 칼럼 이름이 데이터마다 다른 지표인 경우 (허브 589의 visitPop은 중국인 방문인구,
# 국가를 고르지 않고 받은 589-all의 visitPop은 단기체류 외국인 방문인구). METRIC_NAMES보다 먼저 봄
DATASET_METRICS = {
    "hub:589": {"visitPop": "pop_visit_cn"},
    "hub:589-all": {"visitPop": "pop_visit_fs"},
    "hub:590": {"resdPop": "pop_resident_fl"},  # 장기체류 외국인 거주인구
}

# 필드별 가중치: 이름에 맞으면 가장 강하고, 설명문은 약하게.
FIELD_WEIGHTS = {"name": 3.0, "keywords": 2.0, "columns": 1.0, "description": 0.5}
# 부분 일치(조각 겹침)는 이 비율 이상일 때만, 완전 일치의 절반 무게로 셉니다.
PARTIAL_MIN = 0.5
# 내장 허브 데이터는 바로 쓸 수 있고, 읍면동·법정동 단위가 오름의 분석 단위라 조금 앞세웁니다.
SOURCE_PRIOR = {"hub": 0.5, "center": 0.0}
LEVEL_PRIOR = {"emd": 0.3, "bjd": 0.3, "station": 0.1, "observatory": 0.0, "grid": -0.3, "none": 0.0}
# 질문에 읍면동 이름이 있으면 지역별로 나뉜 데이터를 더 앞세웁니다 (LEVEL_PRIOR 대신).
REGION_NAMED_PRIOR = {"emd": 1.5, "bjd": 1.5}
OLD_VERSION_PRIOR = -0.3  # _v01: 같은 데이터의 _v02가 있음
# 한 국가만 담은 데이터는 조금 뒤로: 이름이 같은 «외국인 단기체류»라 «외국인 관광객»에서 국가를 합친
# hub:589-all과 점수가 같아지고 id 순으로 중국인 데이터가 앞섰음. «중국인»을 말하면 그래도 앞 (2026-11-17)
DATASET_PRIOR = {"hub:589": -0.2}
NO_METRIC_PRIOR = -1.0  # 정류소 위치표처럼 셀 지표가 없는 데이터
# 동의어로 펼친 단어는 사용자가 직접 쓴 단어보다 약하게 셉니다.
EXPANDED_WEIGHT = 0.7
TOKEN_RE = re.compile(r"[A-Za-z가-힣][0-9A-Za-z가-힣]*")
# 모든 데이터가 제주 데이터라 구분에 도움이 안 되는 말
STOPWORDS = {"제주", "제주도", "제주시", "서귀포", "서귀포시", "전체", "현황", "정보", "데이터"}
JOSA = ("으로", "에서", "에게", "이", "가", "을", "를", "은", "는", "의", "에", "로", "와", "과", "도")


@lru_cache(maxsize=2)
def _load(path: Path) -> tuple[str, tuple[SpecDataset, ...]]:
    raw = path.read_bytes()
    data = json.loads(raw)
    return hashlib.sha256(raw).hexdigest()[:12], tuple(
        SpecDataset.model_validate(d) for d in data["datasets"]
    )


def load_spec(path: Path = SPEC_DICT_PATH) -> list[SpecDataset]:
    return list(_load(path)[1])


def spec_hash(path: Path = SPEC_DICT_PATH) -> str:
    """실행 기록·보고서 바닥글에 남기는 명세 사전 해시 (12자)."""
    return _load(path)[0]


def get_spec(dataset_id: str, path: Path = SPEC_DICT_PATH) -> SpecDataset:
    for d in _load(path)[1]:
        if d.id == dataset_id:
            return d
    raise KeyError(f"명세 사전에 없는 데이터: {dataset_id}")


def _bigrams(text: str) -> set[str]:
    text = text.replace(" ", "")
    return {text[i : i + 2] for i in range(len(text) - 1)} if len(text) > 1 else {text}


def _strip_josa(token: str) -> str:
    """«소비가» → «소비», «연동과» → «연동». 세 글자 이상 낱말 끝의 조사 하나만 뗍니다."""
    for j in JOSA:
        if len(token) - len(j) >= 2 and token.endswith(j):
            return token[: -len(j)]
    return token


def query_terms(query: str) -> dict[str, tuple[float, list[str]]]:
    """질문 → {개념: (무게, 찾아볼 단어들)}.

    질문의 낱말은 그 자체가 개념(무게 1.0)이고, 동의어 사전에 있는 말은 펼친 단어들을 한 개념으로 묶습니다
    (무게 0.7, 펼친 단어 중 가장 잘 맞는 것 하나만 셈). 숫자(날짜·금액)와 STOPWORDS는 뺍니다.
    """
    tokens = [_strip_josa(t) for t in TOKEN_RE.findall(query)]
    concepts: dict[str, tuple[float, list[str]]] = {
        t: (1.0, [t]) for t in tokens if len(t) >= 2 and t not in STOPWORDS
    }
    compact = query.replace(" ", "")
    for term, expands in sorted(refs.synonyms().items()):
        # 한 글자 동의어(비)는 낱말로 따로 쓴 경우에만 («소비가»의 «비»는 아님)
        if term in tokens or (len(term) >= 2 and term in compact):
            concepts[f"{term}→"] = (EXPANDED_WEIGHT, expands)
    return concepts


@lru_cache(maxsize=1)
def _region_words() -> frozenset[str]:
    """읍면동·법정동 이름과 끝 글자(읍·면·동)를 뗀 이름 («애월읍», «애월»)."""
    names = set(refs.emd()["emd_nm"]) | set(refs.bjd_to_emd()["bjd_nm"])
    stems = {n[:-1] for n in names if len(n) >= 3}
    return frozenset(names | stems)


def mentions_region(query: str) -> bool:
    words = _region_words()
    return any(_strip_josa(t) in words or t in words for t in TOKEN_RE.findall(query))


def _fields(d: SpecDataset) -> dict[str, str]:
    return {
        "name": d.name_ko,
        "keywords": " ".join(d.keywords),
        "columns": " ".join(c.ko for c in d.columns if c.role != "ignore"),
        "description": d.description,
    }


def _term_score(term: str, fields: dict[str, str]) -> float:
    best = 0.0
    grams = _bigrams(term)
    for name, text in fields.items():
        w = FIELD_WEIGHTS[name]
        if term in text:
            best = max(best, w)
            continue
        if len(term) >= 3:
            overlap = len(grams & _bigrams(text)) / len(grams)
            if overlap >= PARTIAL_MIN:
                best = max(best, w * overlap * 0.5)
    return best


def search_spec(
    query: str,
    k: int = 5,
    source: Source | None = None,
    region_level: RegionLevel | None = None,
    path: Path = SPEC_DICT_PATH,
) -> list[SpecHit]:
    """질문에 맞는 데이터 후보를 점수 순으로 k개. 하나도 맞지 않으면 빈 목록.

    같은 점수는 id 순이라 같은 질문에는 늘 같은 결과가 나옵니다.
    """
    terms = query_terms(query)
    level_prior = {**LEVEL_PRIOR, **REGION_NAMED_PRIOR} if mentions_region(query) else LEVEL_PRIOR
    hits = []
    for d in _load(path)[1]:
        if (source and d.source != source) or (region_level and d.region_level != region_level):
            continue
        fields = _fields(d)
        scored = []
        for w, words in terms.values():
            best = max(words, key=lambda x: _term_score(x, fields))
            scored.append((best, w * _term_score(best, fields)))
        matched = list(dict.fromkeys(t for t, s in scored if s > 0))
        if not matched:
            continue
        score = sum(s for _, s in scored) + SOURCE_PRIOR[d.source] + level_prior[d.region_level]
        score += DATASET_PRIOR.get(d.id, 0.0)
        if d.name_ko.endswith("_v01"):
            score += OLD_VERSION_PRIOR
        if not d.metrics:
            score += NO_METRIC_PRIOR
        hits.append(
            SpecHit(
                id=d.id,
                name_ko=d.name_ko,
                score=round(score, 3),
                matched=matched,
                source=d.source,
                grade=d.grade,
                period=d.period,
                region_level=d.region_level,
                available_from=d.available_from,
                available_to=d.available_to,
                dims=dim_columns(d),
                metrics=d.metrics,
            )
        )
    hits.sort(key=lambda h: (-h.score, h.id))
    return hits[:k]


METRIC_FAMILY = {
    "pop": "pop",
    "card": "card",
    "pos": "pos",
    "store": "pos",
    "bus": "bus",
    "rain": "weather",
    "temp": "weather",
}


def dim_columns(ds: SpecDataset) -> list[str]:
    """거르기에 쓸 수 있는 범주 칸 «영문=한국어». 센터 데이터의 dim 칼럼 중 코드(_cd)는 뺍니다.
    지역 칸은 명세에서 region_attr이라 처음부터 들지 않습니다."""
    if ds.source != "center":
        return []
    return [f"{c.en}={c.ko}" for c in filter_columns(ds)]


def filter_columns(ds: SpecDataset) -> list:
    """좁히기에 쓸 수 있는 칸 (화면 목록·계획 점검·AI 안내가 함께 씀). 업종 칸을 앞에."""
    cols = (
        [c for c in ds.columns if c.role == "dim" and not c.en.endswith("_cd")]
        if ds.source == "center"
        else []
    )
    return sorted(cols, key=lambda c: "업종" not in c.ko)


def metric_label(dataset_id: str, metric_id: str) -> str:
    """화면용 지표 이름 (명세 칼럼의 한국어 이름, 예: pos_amt → 총매출액). 못 찾으면 metric_id 그대로."""
    try:
        ds = get_spec(dataset_id)
        col = metric_column(ds, metric_id)
        return next(c.ko for c in ds.columns if c.en == col) or metric_id
    except (KeyError, StopIteration):
        return metric_id


def metric_column(ds: SpecDataset, metric_id: str) -> str:
    """지표 이름 → 그 데이터의 칼럼명 (예: center:1-19의 pos_amt → sale_amt). 없으면 KeyError."""
    names = METRIC_NAMES.get(METRIC_FAMILY.get(metric_id.split("_")[0], ""), {})
    names = {**names, **DATASET_METRICS.get(ds.id, {})}
    for c in ds.columns:
        if c.role in ("count", "amount", "value") and names.get(c.en, c.en) == metric_id:
            return c.en
    raise KeyError(f"{ds.id}에 지표 {metric_id}에 해당하는 칼럼이 없습니다")


# ---------------------------------------------------------------- 판(_v01·_v02)을 한 계열로 (2026-11-09)
# 센터는 같은 데이터를 판을 나눠 냅니다.
# 예: 카드 v01 ~2025-06 / v02 2025-05~, 유동인구 v01 ~2025-04 / v02 2025-05~.
# 계획은 계열 중 하나만 골라도 계열 전체로 보고, 달마다 그달을 덮는 가장 새 판의 파일을 받습니다.
# 예전엔 판 경계에 걸친 기간(2025년 1~12월 등)을 분석할 수 없었고, 판을 AI·폼이 골라야 했음.
_VERSION = re.compile(r"_v(\d+)$")


def series_name(ds: SpecDataset) -> str:
    """판 표시를 뗀 이름 (카드 이용 현황(읍면동)_v01 → 카드 이용 현황(읍면동))."""
    return _VERSION.sub("", ds.name_ko)


def series(dataset_id: str) -> list[SpecDataset]:
    """같은 계열의 판들 (오래된 판부터). 판이 하나뿐이면 그 데이터 하나."""
    ds = get_spec(dataset_id)
    if ds.source != "center" or not _VERSION.search(ds.name_ko):
        return [ds]
    name = series_name(ds)
    same = [  # 지역 단위·주기가 같은 판만 (요일별 v01은 지역 칸이 없어 v02와 이을 수 없음)
        d for d in load_spec()
        if d.source == "center" and series_name(d) == name and _VERSION.search(d.name_ko)
        and d.region_level == ds.region_level and d.period == ds.period
    ]  # fmt: skip
    return sorted(same, key=lambda d: int(_VERSION.search(d.name_ko).group(1)))


def series_ids(dataset_ids: list[str]) -> list[str]:
    """계획의 데이터 id들 + 같은 계열의 다른 판 (파일 알아보기·좁히기 칸 확인에 씀)."""
    return list(dict.fromkeys(d.id for i in dataset_ids for d in series(i)))


def version_months(dataset_id: str, months: list[str]) -> dict[str, list[str]]:
    """달(YYYY-MM)마다 그달을 덮는 가장 새 판 → {판 id: 달 목록}. 어느 판도 덮지 않는 달은 마지막 판에 둡니다
    (그달이 없다는 것은 계획 점검이 따로 알림). 겹치는 달(카드 2025-05~06)은 새 판."""
    members = series(dataset_id)
    out: dict[str, list[str]] = {}
    for m in months:
        cover = [d for d in members if (d.available_from or "0000-00") <= m <= (d.available_to or "9999-99")]
        out.setdefault((cover or members)[-1].id, []).append(m)
    return out
