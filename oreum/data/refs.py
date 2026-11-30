"""참조표(data/ref/) 읽기.

모두 공개 정보로 만든 표입니다 (센터 명세서 부록, 제주데이터허브 공개 데이터, 기상청 지점 정보).
만드는 법과 출처는 data/ref/README.md, 다시 만들기는 scripts/build_refs.py.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

from oreum.config import REF_DIR

_STR = {"emd_cd": str, "neighbor_cd": str, "stn_id": str, "station_id": str}


def _read(name: str, ref_dir: Path = REF_DIR) -> pd.DataFrame:
    return pd.read_csv(ref_dir / name, dtype=_STR, encoding="utf-8")


@lru_cache(maxsize=1)
def emd() -> pd.DataFrame:
    """행정동 43곳: idx(0~42, 재방문 코드 번호), emd_cd(8자리), city, emd_nm, urban."""
    return _read("emd.csv")


@lru_cache(maxsize=1)
def bjd_to_emd() -> pd.DataFrame:
    """법정동 → 행정동. 같은 이름이 두 시에 있으므로(월평동) 키는 (city, bjd_nm)."""
    return _read("bjd_to_emd.csv")


@lru_cache(maxsize=1)
def adjacency() -> dict[str, set[str]]:
    """행정동 코드 → 인접 행정동 코드 집합 (비교 지역·가짜 사건에서 인접 제외용)."""
    out: dict[str, set[str]] = {cd: set() for cd in emd()["emd_cd"]}
    for row in _read("emd_adjacency.csv").itertuples():
        out[row.emd_cd].add(row.neighbor_cd)
    return out


@lru_cache(maxsize=1)
def emd_to_observatory() -> dict[str, str]:
    """행정동 코드 → 가장 가까운 ASOS 관측소 번호 (강수일 민감도용)."""
    df = _read("emd_to_observatory.csv")
    return dict(zip(df["emd_cd"], df["stn_id"], strict=True))


@lru_cache(maxsize=1)
def synonyms() -> dict[str, list[str]]:
    """검색어 → 펼칠 단어들 (search_spec용)."""
    df = _read("synonyms.csv")
    return {t: e.split() for t, e in zip(df["term"], df["expands_to"], strict=True)}


@lru_cache(maxsize=1)
def pos_biz() -> pd.DataFrame:
    """외식업 포스 업종 표 (명세서 1-19 «(참고표1) 업종코드표»): biz_mid_cd, biz_mid_nm, biz_small_cd,
    biz_small_nm. 센터 실제 파일의 값과 같은지는 확인하지 못했습니다 (2026-11-16)."""
    return _read("pos_biz.csv")


@lru_cache(maxsize=1)
def biz_words() -> dict[str, tuple[str, str]]:
    """흔히 쓰는 업종 말 → (업종 표의 칸, 그 칸의 이름). 예: 카페 → (biz_small_nm, 커피전문점).
    업종 표의 이름에 들어 있지 않은 말만 둡니다 («치킨»은 «후라이드/양념치킨»에 들어 있어 넣지 않음)."""
    df = _read("biz_words.csv")
    return {w: (c, n) for w, c, n in zip(df["word"], df["column"], df["name"], strict=True)}


@lru_cache(maxsize=1)
def events() -> pd.DataFrame:
    """행사표. verified=1만 출처를 확인한 것. alias: 사용자가 부르는 이름 (띄어 여럿).
    AI 머리말(event_lines)과 «말한 행사의 날짜» 대조(plan.notes)가 씁니다. 예전엔 쓰는 곳이 없어
    AI가 행사 날짜를 기억으로만 댔음 (2026-11-09: 2025년 방어축제가 선택지에서 빠짐)."""
    return _read("events.csv", REF_DIR).assign(
        start=lambda d: pd.to_datetime(d["start"]).dt.date, end=lambda d: pd.to_datetime(d["end"]).dt.date
    )


def event_groups() -> dict[str, pd.DataFrame]:
    """부르는 이름(alias 첫 낱말) → 그 행사의 해마다 행 (날짜순)."""
    ev = events()
    key = ev["alias"].str.split().str[0]
    return {k: g.sort_values("start") for k, g in ev.groupby(key)}


def event_lines(today) -> list[str]:
    """AI 머리말용 줄. 예: «방어축제(대정읍): 2024-11-28~2024-12-01, …,
    2026-11-19~2026-11-22(아직 안 열림, 날짜 미확인)»."""
    out = []
    for alias, g in event_groups().items():
        spans = []
        for r in g.itertuples():
            tags = [t for t, on in (("아직 안 열림", r.start > today), ("날짜 미확인", not r.verified)) if on]
            spans.append(f"{r.start}~{r.end}" + (f"({', '.join(tags)})" if tags else ""))
        out.append(f"{alias}({g['emd_nm'].iloc[0]}): " + ", ".join(spans))
    return out


def emd_code(name: str, city: str | None = None) -> str:
    """행정동 이름 → 코드. 같은 이름이 없으므로 city는 확인용."""
    df = emd()
    hit = df[(df["emd_nm"] == name) & ((df["city"] == city) if city else True)]
    if len(hit) != 1:
        raise KeyError(f"행정동을 찾을 수 없습니다: {city or ''} {name}".strip())
    return str(hit["emd_cd"].iloc[0])
