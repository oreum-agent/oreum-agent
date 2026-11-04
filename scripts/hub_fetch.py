"""제주데이터허브 Open API에서 일별 데이터를 받아 날짜별 CSV로 쌓습니다.

- 한 번 호출에 최대 100행(limit)이라 하루치를 여러 페이지(number)로 나눠 받습니다.
- 이미 받은 날짜는 건너뛰므로, 한도에 걸려 멈춰도 다시 실행하면 이어서 받습니다.
- 하루 호출 한도(데이터별)를 넘지 않도록 --max-calls로 이번 실행의 호출 수를 제한합니다.

사용 예:
    python scripts/hub_fetch.py pop --start 2023-11-01 --end 2024-12-31 --max-calls 950
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache" / "hub"
PAGE = 100  # API가 허용하는 최대 행 수. 150 이상이면 HTTP 500

DATASETS = {
    # 읍면동 단위 내국인 유동인구 (hub data/583)
    "pop": {
        "api": "Daaa1t3at3tt8a8DD3t55538t35Dab1t",
        "params": {},
        "fields": ["baseDate", "city", "emd", "gender", "ageGroup", "resdPop", "workPop", "visitPop"],
    },
    # 일일 정류소별 버스 이용자 정보 (hub data/613), 승차만
    "bus": {
        "api": "1b1ta1a1ba6t6a1ttt3bD6b1tb1t1D3t",
        "params": {"moveType": "승차"},
        "fields": ["baseDate", "stationId", "stationName", "moveType", "priceType", "payType", "userCount"],
    },
}


class QuotaExceeded(Exception):
    pass


def hub_key() -> str:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("JEJU_HUB_KEY="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    sys.exit(".env에 JEJU_HUB_KEY가 없습니다.")


def call(api: str, key: str, params: dict) -> dict:
    url = f"https://open.jejudatahub.net/api/proxy/{api}/{key}?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            # 403·429는 한도 초과나 권한 문제라 재시도해도 소용없습니다.
            if e.code in (403, 429):
                raise QuotaExceeded(f"HTTP {e.code}") from e
            if attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def fetch_day(name: str, day: date, key: str, budget: list[int]) -> int | None:
    """하루치를 받아 CSV로 저장하고 행 수를 돌려줍니다. 예산이 모자라면 None."""
    ds = DATASETS[name]
    out = CACHE / name / f"{day:%Y%m%d}.csv"
    rows: list[dict] = []
    number = 1
    while True:
        if budget[0] <= 0:
            return None
        params = {
            "startDate": f"{day:%Y%m%d}",
            "endDate": f"{day:%Y%m%d}",
            **ds["params"],
            "limit": PAGE,
            "number": number,
        }
        j = call(ds["api"], key, params)
        budget[0] -= 1
        rows.extend(j.get("data") or [])
        if not j.get("hasMore"):
            break
        number += 1
    total = j.get("totCnt")
    if total is not None and total != len(rows):
        raise RuntimeError(f"{day}: totCnt {total} != 받은 행 {len(rows)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ds["fields"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(out)  # 다 받은 날짜만 저장되도록
    return len(rows)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("dataset", choices=DATASETS)
    p.add_argument("--start", required=True, type=date.fromisoformat)
    p.add_argument("--end", required=True, type=date.fromisoformat)
    p.add_argument("--max-calls", type=int, default=950, help="이번 실행에서 쓸 최대 호출 수")
    p.add_argument("--newest-first", action="store_true", help="최근 날짜부터 받기")
    a = p.parse_args()

    key = hub_key()
    days = [a.start + timedelta(d) for d in range((a.end - a.start).days + 1)]
    if a.newest_first:
        days.reverse()
    todo = [d for d in days if not (CACHE / a.dataset / f"{d:%Y%m%d}.csv").exists()]
    print(f"{a.dataset}: 기간 {len(days)}일 중 남은 {len(todo)}일, 호출 예산 {a.max_calls}회", flush=True)

    budget = [a.max_calls]
    done = empty = 0
    try:
        for d in todo:
            n = fetch_day(a.dataset, d, key, budget)
            if n is None:
                break
            done += 1
            empty += n == 0
            if done % 10 == 0:
                print(f"  {d} 까지 {done}일 저장, 남은 예산 {budget[0]}회", flush=True)
    except QuotaExceeded as e:
        print(f"한도 또는 권한 문제로 멈춤: {e}", flush=True)
    used = a.max_calls - budget[0]
    print(f"끝: {done}일 저장(빈 날 {empty}), 남은 날 {len(todo) - done}일, 쓴 호출 {used}회", flush=True)


if __name__ == "__main__":
    main()
