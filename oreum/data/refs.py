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
def events() -> pd.DataFrame:
    """사건 후보 (시연·골든셋용). verified=1만 출처를 확인한 것."""
    return _read("events.csv", REF_DIR).assign(
        start=lambda d: pd.to_datetime(d["start"]).dt.date, end=lambda d: pd.to_datetime(d["end"]).dt.date
    )


def emd_code(name: str, city: str | None = None) -> str:
    """행정동 이름 → 코드. 같은 이름이 없으므로 city는 확인용."""
    df = emd()
    hit = df[(df["emd_nm"] == name) & ((df["city"] == city) if city else True)]
    if len(hit) != 1:
        raise KeyError(f"행정동을 찾을 수 없습니다: {city or ''} {name}".strip())
    return str(hit["emd_cd"].iloc[0])
