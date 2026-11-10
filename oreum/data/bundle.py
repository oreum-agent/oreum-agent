"""허브 내장 데이터(data/hub/) 만들기·읽기.

허브 유동인구(data/583) 원본은 하루 688행(행정동 43 × 성별 2 × 연령대 8, 2021년 이전은 774행)입니다.
분석에는 행정동·일 합계만 쓰므로 성별·연령을 합쳐 하루 43행으로 줄여 내장합니다.
표준 패널 칼럼은 노션 «데이터 설계» 5장.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from oreum.config import HUB_BUNDLE_DIR
from oreum.data import refs

POP_FILE = "pop_daily.csv.gz"
RAIN_FILE = "rain_daily.csv.gz"  # 기상청 ASOS 일강수 (scripts/build_rain_bundle.py)
MANIFEST_FILE = "manifest.json"
POP_ROWS_PER_DAY = {688, 774}  # 2023년부터 688, 2021년 이전 774 (연령대 체계 변경)
POP_METRICS = {"pop_visit": "visit", "pop_resident": "resident", "pop_worker": "worker"}
PANEL_COLUMNS = [
    "period", "date", "emd_cd", "emd_nm", "metric_id", "value", "count", "source_id", "grade", "synthetic",
]  # fmt: skip


class BundleError(ValueError):
    """원본 하루치가 기대한 모양이 아님."""


def aggregate_pop_day(rows: Iterable[dict]) -> pd.DataFrame:
    """허브 유동인구 하루치 원본 행 → 행정동 43행 (date, emd_cd, visit, resident, worker).

    행 수, 행정동 이름, 날짜가 하나인지 검사하고 맞지 않으면 BundleError.
    """
    df = pd.DataFrame(list(rows))
    if df.empty:
        raise BundleError("빈 날")
    if len(df) not in POP_ROWS_PER_DAY:
        raise BundleError(f"행 수 {len(df)} (기대 {sorted(POP_ROWS_PER_DAY)})")
    days = df["baseDate"].unique()
    if len(days) != 1:
        raise BundleError(f"날짜가 여러 개: {sorted(days)[:3]}")
    names = refs.emd().set_index(["city", "emd_nm"])["emd_cd"]
    keys = list(zip(df["city"], df["emd"], strict=True))
    unknown = sorted({k for k in keys if k not in names.index})
    if unknown:
        raise BundleError(f"모르는 행정동: {unknown[:3]}")
    df["emd_cd"] = [names[k] for k in keys]
    for src in ("visitPop", "resdPop", "workPop"):
        df[src] = pd.to_numeric(df[src], errors="raise")
    out = (
        df.groupby("emd_cd", as_index=False)[["visitPop", "resdPop", "workPop"]]
        .sum()
        .rename(columns={"visitPop": "visit", "resdPop": "resident", "workPop": "worker"})
    )
    if len(out) != len(refs.emd()):
        raise BundleError(f"행정동 {len(out)}곳 (기대 {len(refs.emd())})")
    d = str(days[0])
    out.insert(0, "date", f"{d[:4]}-{d[4:6]}-{d[6:]}")
    return out


MAX_GAP_DAYS = 7  # 내장 기간 안에서 봐주는 빈 날 수 (검사에서 뺀 날 등). 이보다 길게 비면 거기서 끊음


def continuous_span(dates: Iterable[str], max_gap: int = MAX_GAP_DAYS) -> tuple[str, str] | None:
    """첫날부터 끊기지 않고 이어지는 기간 (첫날, 마지막 날). max_gap일보다 길게 비면 그 앞에서 끝냅니다.

    허브 한도 때문에 며칠에 나눠 받으면 캐시에 떨어진 날이 생길 수 있음 (2026-11-10, 2025년을 뒤쪽부터 받음).
    그대로 첫날~마지막 날로 묶으면 화면은 빈 몇 달까지 «내장 데이터 기간»으로 보이고, 보충도 그 빈 날을
    내장에 있다고 여겨 받지 않았음. 떨어진 날은 캐시에 남겨 두었다가 사이가 채워지면 묶습니다.
    """
    have = sorted({pd.Timestamp(d) for d in dates})
    if not have:
        return None
    end = have[0]
    for d in have[1:]:
        if (d - end).days - 1 > max_gap:
            break
        end = d
    return have[0].strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")


def missing_days(dates: Iterable[str]) -> list[str]:
    """첫날~마지막 날 사이에 빠진 날짜 (YYYY-MM-DD)."""
    have = sorted(set(dates))
    if not have:
        return []
    full = pd.date_range(have[0], have[-1], freq="D").strftime("%Y-%m-%d")
    return sorted(set(full) - set(have))


def manifest(bundle_dir: Path = HUB_BUNDLE_DIR) -> dict:
    path = bundle_dir / MANIFEST_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


@lru_cache(maxsize=4)
def _pop_raw(bundle_dir: Path) -> pd.DataFrame:
    return pd.read_csv(bundle_dir / POP_FILE, dtype={"emd_cd": str}, encoding="utf-8")


def load_pop(
    metric_id: str = "pop_visit",
    start: date | None = None,
    end: date | None = None,
    bundle_dir: Path = HUB_BUNDLE_DIR,
    extra: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """내장 유동인구 → 표준 패널 (데이터 설계 5장). count는 추정치라 없음(None).

    extra는 허브에서 보충한 날(같은 칼럼: date, emd_cd, visit, resident, worker).
    내장 데이터와 겹치는 날은 내장 데이터를 씁니다.
    """
    if metric_id not in POP_METRICS:
        raise KeyError(f"모르는 지표: {metric_id}")
    raw = _pop_raw(bundle_dir)
    if extra is not None and not extra.empty:
        extra = extra[~extra["date"].isin(set(raw["date"]))]
        raw = pd.concat([raw, extra.astype({"emd_cd": str})], ignore_index=True)
    df = raw[["date", "emd_cd", POP_METRICS[metric_id]]].rename(columns={POP_METRICS[metric_id]: "value"})
    df = df.assign(date=pd.to_datetime(df["date"]).dt.date)
    if start:
        df = df[df["date"] >= start]
    if end:
        df = df[df["date"] <= end]
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    panel = df.assign(
        period="D",
        emd_nm=df["emd_cd"].map(names),
        metric_id=metric_id,
        count=None,
        source_id="hub:583",
        grade="O",
        synthetic=False,
    )
    return panel[PANEL_COLUMNS].reset_index(drop=True)


@lru_cache(maxsize=4)
def _rain_raw(bundle_dir: Path) -> pd.DataFrame:
    return pd.read_csv(bundle_dir / RAIN_FILE, dtype={"stn_id": str}, encoding="utf-8")


def rain_coverage(bundle_dir: Path = HUB_BUNDLE_DIR) -> tuple[date, date] | None:
    """내장 강수가 덮는 기간. 없으면 None (판정 상한 «약함»)."""
    m = manifest(bundle_dir).get("rain")
    if not m or not (bundle_dir / RAIN_FILE).exists():
        return None
    return date.fromisoformat(m["start"]), date.fromisoformat(m["end"])


def load_rain(start: date, end: date, bundle_dir: Path = HUB_BUNDLE_DIR) -> pd.DataFrame | None:
    """내장 강수 → (date, stn_id, rain_mm). 기간을 다 덮지 못하면 None (엔진이 RAIN_MISSING으로 처리)."""
    cov = rain_coverage(bundle_dir)
    if cov is None or start < cov[0] or end > cov[1]:
        return None
    df = _rain_raw(bundle_dir)
    df = df.assign(date=pd.to_datetime(df["date"]).dt.date)
    return df[(df["date"] >= start) & (df["date"] <= end)].reset_index(drop=True)


def rejected_days(bundle_dir: Path = HUB_BUNDLE_DIR) -> set[date]:
    """묶을 때 검사에 걸려 뺀 날 (manifest의 rejected, 예: 행 수 687 — 허브 표에 한 칸이 빠짐)."""
    out = set()
    for r in manifest(bundle_dir).get("pop", {}).get("rejected", []):
        stem = Path(r["file"]).stem
        out.add(date(int(stem[:4]), int(stem[4:6]), int(stem[6:8])))
    return out


@lru_cache(maxsize=4)
def _pop_dates(bundle_dir: Path) -> frozenset[date]:
    return frozenset(pd.to_datetime(_pop_raw(bundle_dir)["date"].drop_duplicates()).dt.date)


def absent_days(start: date, end: date, bundle_dir: Path = HUB_BUNDLE_DIR) -> list[date]:
    """내장 기간 안인데 자료가 없는 날 (검사에서 뺀 날·허브에 없던 날). 내장 기간 밖은 셈하지 않음."""
    cov = coverage(bundle_dir)
    if cov is None or not (bundle_dir / POP_FILE).exists():
        return []
    a, b = max(start, cov[0]), min(end, cov[1])
    have = _pop_dates(bundle_dir)
    return [d.date() for d in pd.date_range(a, b, freq="D") if d.date() not in have] if a <= b else []


def coverage(bundle_dir: Path = HUB_BUNDLE_DIR) -> tuple[date, date] | None:
    """내장 유동인구가 덮는 기간 (첫날, 마지막 날). 화면의 «데이터 기간» 표시용."""
    m = manifest(bundle_dir).get("pop")
    if not m:
        return None
    return date.fromisoformat(m["start"]), date.fromisoformat(m["end"])
