"""허브 원본 캐시(data/cache/hub/)를 행정동·일 합계로 줄여 내장 파일(data/hub/)을 만듭니다.

- data/hub/pop_daily.csv.gz  유동인구(data/583) 행정동·일 합계: date, emd_cd, visit, resident, worker
- data/hub/pop_cn_daily.csv.gz  외국인 단기체류 유동인구(data/589) 가운데 중국: date, emd_cd, visit
- data/hub/pop_fs_daily.csv.gz  같은 589를 국가를 고르지 않고 받아 국가 10종을 더한 것: date, emd_cd, visit
- data/hub/pop_fl_daily.csv.gz  외국인 장기체류 유동인구(data/590) 거주인구 (국가 합): date, emd_cd, resident
- data/hub/manifest.json     기간·빠진 날·검사 결과 (뺀 날 rejected, 그날만 뺀 행정동 partial)

같은 캐시면 같은 파일이 나오도록(gzip 시각 0) 만듭니다. 하루치 표가 이상하면 그날은 빼고, 어느 행정동의 칸이
모자라면 그 행정동만 그날 빼고 manifest에 적습니다 (oreum.data.bundle.aggregate_pop_day).

사용 예:
    uv run python scripts/build_hub_bundle.py
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from oreum.data import refs  # noqa: E402
from oreum.data.bundle import (  # noqa: E402
    CN_FILE,
    FOREIGN,
    MANIFEST_FILE,
    POP_FILE,
    BundleError,
    ForeignBundle,
    aggregate_cn_day,
    aggregate_foreign_day,
    aggregate_pop_day,
    continuous_span,
    date_runs,
    missing_days,
)

CACHE = ROOT / "data" / "cache" / "hub"
OUT = ROOT / "data" / "hub"


def write_gz(df: pd.DataFrame, name: str) -> None:
    """같은 표면 같은 파일이 나오게 (gzip 시각 0)."""
    buf = io.StringIO()
    df.to_csv(buf, index=False, lineterminator="\n")
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / name).open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(buf.getvalue().encode("utf-8"))


def build_cn(first: str, last: str) -> dict | None:
    """중국인 방문인구(589). 내국인 묶음의 기간(first~last) 안만 넣습니다. 캐시가 없으면 None.

    내국인과 달리 «가장 길게 이어지는 기간»으로 자르지 않습니다: 허브가 2025-04-01~05-31을 내주지 않아
    (2026-11-16, 500 오류) 그 규칙이면 그 뒤 15개월이 통째로 빠집니다. 빈 구간은 manifest의 holes에 적습니다.
    """
    days, rejected, partial = [], [], []
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    for f in sorted((CACHE / "pop_cn").glob("*.csv")):
        d = f"{f.stem[:4]}-{f.stem[4:6]}-{f.stem[6:8]}"
        if not first <= d <= last:
            continue
        with f.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        try:
            day = aggregate_cn_day(rows)
        except BundleError as e:
            rejected.append({"file": f.name, "reason": str(e)})
            continue
        days.append(day.frame)
        partial += [
            {"date": d, "emd_cd": c, "emd_nm": names[c], "reason": why} for c, why in day.dropped.items()
        ]
    if not days:
        return None
    df = pd.concat(days, ignore_index=True).sort_values(["date", "emd_cd"])
    write_gz(df, CN_FILE)
    dates = df["date"].unique().tolist()
    lack = sorted(set(pd.date_range(first, last, freq="D").strftime("%Y-%m-%d")) - set(dates))
    info = {
        "dataset_id": "hub:589",
        "name_ko": "읍면동 단위 외국인 단기체류 유동인구 (중국)",
        "source": "제주데이터허브 Open API (https://www.jejudatahub.net/data/view/data/589)",
        "file": CN_FILE,
        "nationality": "중국",
        "start": first,
        "end": last,
        "n_days": len(dates),
        "missing_days": lack,
        "holes": [{"start": a, "end": b, "days": n} for a, b, n in date_runs(lack)],
        "rejected": rejected,
        "partial": partial,
        "rows": len(df),
        "emd_per_day": 43,
    }
    print(
        f"{CN_FILE}: {first} ~ {last}, {info['n_days']}일, 빈 구간 {len(info['holes'])}곳({len(lack)}일), "
        f"제외 {len(rejected)}일, 그날만 뺀 행정동 {len(partial)}건"
    )
    return info


def build_foreign(spec: ForeignBundle, first: str, last: str) -> dict | None:
    """국가를 고르지 않고 받은 외국인 유동인구. 내국인 묶음의 기간(first~last) 안만. 캐시가 없으면 None.

    중국인 묶음(build_cn)과 같은 까닭으로 «가장 길게 이어지는 기간»으로 자르지 않고, 빈 구간은 holes에.
    """
    days, rejected, partial = [], [], []
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    for f in sorted((CACHE / spec.name).glob("*.csv")):
        d = f"{f.stem[:4]}-{f.stem[4:6]}-{f.stem[6:8]}"
        if not first <= d <= last:
            continue
        with f.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        try:
            day = aggregate_foreign_day(rows, spec)
        except BundleError as e:
            rejected.append({"file": f.name, "reason": str(e)})
            continue
        days.append(day.frame)
        partial += [
            {"date": d, "emd_cd": c, "emd_nm": names[c], "reason": why} for c, why in day.dropped.items()
        ]
    if not days:
        return None
    df = pd.concat(days, ignore_index=True).sort_values(["date", "emd_cd"])
    df[spec.col] = df[spec.col].round(2)
    write_gz(df, spec.file)
    dates = df["date"].unique().tolist()
    lack = sorted(set(pd.date_range(first, last, freq="D").strftime("%Y-%m-%d")) - set(dates))
    info = {
        "dataset_id": spec.dataset_id,
        "name_ko": spec.name_ko,
        "source": f"제주데이터허브 Open API (https://www.jejudatahub.net/data/view/data/{spec.hub_no})",
        "file": spec.file,
        "start": first,
        "end": last,
        "n_days": len(dates),
        "missing_days": lack,
        "holes": [{"start": a, "end": b, "days": n} for a, b, n in date_runs(lack)],
        "rejected": rejected,
        "partial": partial,
        "rows": len(df),
        "emd_per_day": 43,
    }
    print(
        f"{spec.file}: {first} ~ {last}, {info['n_days']}일, 빈 구간 {len(info['holes'])}곳({len(lack)}일), "
        f"제외 {len(rejected)}일, 그날만 뺀 행정동 {len(partial)}건"
    )
    return info


def build_pop() -> dict:
    files = sorted((CACHE / "pop").glob("*.csv"))
    days, rejected, partial = [], [], []
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    for f in files:
        with f.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        try:
            day = aggregate_pop_day(rows)
        except BundleError as e:
            rejected.append({"file": f.name, "reason": str(e)})
            continue
        days.append(day.frame)
        d = f"{f.stem[:4]}-{f.stem[4:6]}-{f.stem[6:8]}"
        partial += [
            {"date": d, "emd_cd": c, "emd_nm": names[c], "reason": why} for c, why in day.dropped.items()
        ]
    if not days:
        raise SystemExit("유동인구 캐시가 없습니다. scripts/hub_fetch.py pop 으로 먼저 받으세요.")
    df = pd.concat(days, ignore_index=True).sort_values(["date", "emd_cd"])
    # 가장 길게 이어지는 기간만 묶음. 크게 떨어진 날(나눠 받는 중, 예년 같은 기간만 받은 조각)은 캐시에만 둠
    first, last = continuous_span(df["date"].unique())
    apart = sorted(d for d in df["date"].unique() if not first <= d <= last)
    df = df[(df["date"] >= first) & (df["date"] <= last)]
    for col in ("visit", "resident", "worker"):
        df[col] = df[col].round(2)

    write_gz(df, POP_FILE)

    dates = df["date"].unique().tolist()
    info = {
        "dataset_id": "hub:583",
        "name_ko": "읍면동 단위 내국인 유동인구",
        "source": "제주데이터허브 Open API (https://www.jejudatahub.net/data/view/data/583)",
        "file": POP_FILE,
        "start": min(dates),
        "end": max(dates),
        "n_days": len(dates),
        "missing_days": missing_days(dates),
        "rejected": rejected,
        "partial": [p for p in partial if first <= p["date"] <= last],
        "rows": len(df),
        "emd_per_day": 43,
    }
    print(
        f"{POP_FILE}: {info['start']} ~ {info['end']}, {info['n_days']}일, "
        f"빠진 날 {len(info['missing_days'])}일, 제외 {len(rejected)}일, "
        f"그날만 뺀 행정동 {len(info['partial'])}건"
    )
    if apart:
        print(
            f"떨어진 {len(apart)}일({apart[0]} ~ {apart[-1]})은 사이가 비어 이번엔 묶지 않았습니다. "
            f"{first} ~ {last}에 이어지도록 사이를 받으면 묶입니다."
        )
    return info


FOREIGN_FROM = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--foreign-from=")), None)


def main() -> None:
    path = OUT / MANIFEST_FILE
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    manifest = {"built": date.today().isoformat(), "pop": build_pop()}
    # 외국인 묶음의 첫날은 전에 묶은 첫날 그대로: 내국인만 앞 기간(2019년~)을 먼저 넣었고(2026-11-18) 외국인은
    # 앞 기간을 나눠 받는 중이라 내국인의 첫날에 맞추면 받지 못한 날이 모두 «빈 구간»으로 적힘.
    # 외국인도 앞 기간을 다 받으면 --foreign-from 으로 첫날을 정해 다시 묶음
    last = manifest["pop"]["end"]

    def first_of(name: str) -> str:
        return FOREIGN_FROM or old.get(name, {}).get("start") or manifest["pop"]["start"]

    # 중국인 방문인구는 캐시가 있으면 다시 만들고, 없으면(다른 PC) 전에 묶은 것을 그대로 둠
    cn = build_cn(first_of("pop_cn"), last)
    if cn or "pop_cn" in old:
        manifest["pop_cn"] = cn or old["pop_cn"]
    for spec in FOREIGN.values():
        info = build_foreign(spec, first_of(spec.name), last)
        if info or spec.name in old:
            manifest[spec.name] = info or old[spec.name]
    if "rain" in old:  # 강수는 scripts/build_rain_bundle.py가 따로 만듦 → 그대로 둠
        manifest["rain"] = old["rain"]
    (OUT / MANIFEST_FILE).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{MANIFEST_FILE} 저장")


if __name__ == "__main__":
    main()
