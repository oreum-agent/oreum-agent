"""제주데이터허브 Open API — 날짜별 원본을 캐시(data/cache/hub/)에 쌓고, 내장 데이터 밖 날짜를 보충합니다.

도구(API) 설계 2.3·7.1:
- 한 번에 최대 100행(limit), 페이지는 number. totCnt와 받은 행 수가 다르면 그날은 저장하지 않음
- 403·429는 한도·권한 문제라 바로 멈춤, 5xx·타임아웃은 2회 재시도(2·4초)
- 하루 호출 수를 data/cache/hub/quota.json에 데이터별로 적고, 한도의 95%에서 멈춤
- 키는 URL에 들어가므로 오류 문구·로그에 남기지 않음 (mask_key)
scripts/hub_fetch.py(개발용 대량 수집)와 앱의 보충(fetch_hub)이 같은 함수를 씁니다.
"""

from __future__ import annotations

import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from oreum.config import CACHE_DIR, mask_key, read_env
from oreum.data import bundle

HUB_CACHE = CACHE_DIR / "hub"
PAGE = 100  # API가 허용하는 최대 행 수. 150 이상이면 HTTP 500
DAILY_QUOTA = 1000  # 데이터별 하루 호출 한도 (기본값, 증량 신청 중)
QUOTA_STOP = 0.95
DATASETS = {
    # 읍면동 단위 내국인 유동인구 (hub data/583)
    "pop": {
        "id": "hub:583",
        "api": "Daaa1t3at3tt8a8DD3t55538t35Dab1t",
        "params": {},
        "fields": ["baseDate", "city", "emd", "gender", "ageGroup", "resdPop", "workPop", "visitPop"],
    },
    # 일일 정류소별 버스 이용자 정보 (hub data/613), 승차만
    "bus": {
        "id": "hub:613",
        "api": "1b1ta1a1ba6t6a1ttt3bD6b1tb1t1D3t",
        "params": {"moveType": "승차"},
        "fields": ["baseDate", "stationId", "stationName", "moveType", "priceType", "payType", "userCount"],
    },
}


class QuotaExceeded(Exception):
    """403·429 또는 이번 실행·오늘의 호출 예산이 바닥남."""


class HubError(RuntimeError):
    """허브 응답이 이상함 (totCnt 불일치 등). 문구에 키는 들어가지 않습니다."""


def hub_key() -> str | None:
    return read_env("JEJU_HUB_KEY")


RETRY_WAITS = (2, 5, 10, 20, 40)  # 허브 서버가 가끔 502를 냄 (2026-11-05 같은 요청이 됐다 안 됐다 함)


def call(api: str, key: str, params: dict, waits: tuple[float, ...] = RETRY_WAITS) -> dict:
    url = f"https://open.jejudatahub.net/api/proxy/{api}/{key}?" + urllib.parse.urlencode(params)
    for attempt in range(len(waits) + 1):
        last = attempt == len(waits)
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):  # 한도 초과나 권한 문제라 재시도해도 소용없음
                raise QuotaExceeded(f"HTTP {e.code}") from None
            if last:
                raise HubError(f"허브 응답 오류 HTTP {e.code} (키 {mask_key(key)})") from None
        except (urllib.error.URLError, TimeoutError):
            if last:
                raise HubError(f"허브에 연결하지 못했습니다 (키 {mask_key(key)})") from None
        time.sleep(waits[attempt])
    raise HubError("허브 호출 실패")


# ---------------------------------------------------------------- 하루 호출 수 기록


def _quota_path(cache: Path) -> Path:
    return cache / "quota.json"


def calls_used_today(name: str, today: date | None = None, cache: Path = HUB_CACHE) -> int:
    path = _quota_path(cache)
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get(str(today or date.today()), {}).get(name, 0))


def _add_calls(name: str, n: int, today: date, cache: Path) -> None:
    path = _quota_path(cache)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    day = data.setdefault(str(today), {})
    day[name] = int(day.get(name, 0)) + n
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def calls_left_today(name: str, today: date | None = None, cache: Path = HUB_CACHE) -> int:
    return max(0, int(DAILY_QUOTA * QUOTA_STOP) - calls_used_today(name, today, cache))


# ---------------------------------------------------------------- 하루치 받기


def fetch_day(name: str, day: date, key: str, budget: list[int], cache: Path = HUB_CACHE) -> int | None:
    """하루치를 받아 CSV로 저장하고 행 수를 돌려줍니다. 예산이 모자라면 None (그날은 저장 안 함)."""
    ds = DATASETS[name]
    out = cache / name / f"{day:%Y%m%d}.csv"
    rows: list[dict] = []
    number = 1
    while True:
        if budget[0] <= 0:
            return None
        params = {"startDate": f"{day:%Y%m%d}", "endDate": f"{day:%Y%m%d}", **ds["params"], "limit": PAGE,
                  "number": number}  # fmt: skip
        j = call(ds["api"], key, params)
        budget[0] -= 1
        rows.extend(j.get("data") or [])
        if not j.get("hasMore"):
            break
        number += 1
    total = j.get("totCnt")
    if total is not None and total != len(rows):
        raise HubError(f"{day}: totCnt {total} != 받은 행 {len(rows)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ds["fields"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(out)  # 다 받은 날짜만 저장되도록
    return len(rows)


def fetch_days(
    name: str,
    days: list[date],
    key: str,
    max_calls: int,
    *,
    today: date | None = None,
    cache: Path = HUB_CACHE,
) -> tuple[int, int]:
    """캐시에 없는 날만 받습니다. 돌려주는 값: (저장한 날 수, 쓴 호출 수).

    오늘 쓴 호출은 quota.json에 더합니다.
    """
    today = today or date.today()
    budget = [max_calls]
    done = 0
    # 하루치마다 바로 적음: 예전엔 끝에서만 적어, 도중에 끊으면 쓴 호출이 0회로 남았음 (2026-11-10)
    recorded = 0
    try:
        for d in days:
            if (cache / name / f"{d:%Y%m%d}.csv").exists():
                continue
            got = fetch_day(name, d, key, budget, cache)
            used = max_calls - budget[0]
            _add_calls(name, used - recorded, today, cache)
            recorded = used
            if got is None:
                break
            done += 1
    finally:
        _add_calls(name, max_calls - budget[0] - recorded, today, cache)
    return done, max_calls - budget[0]


# ---------------------------------------------------------------- 앱의 보충 (fetch_hub)


@dataclass
class HubCoverage:
    coverage: tuple[date, date] | None
    days_missing: list[date] = field(default_factory=list)
    source: str = "bundled"  # bundled | api | mixed
    calls_used: int = 0
    calls_left_today: int = 0
    note: str | None = None  # 화면에 보일 한 줄 (받지 못한 이유 등)


def cached_pop(start: date, end: date, cache: Path = HUB_CACHE) -> pd.DataFrame:
    """캐시에 있는 유동인구 원본 → 행정동·일 합계 (bundle과 같은 칼럼). 이상한 날은 뺍니다."""
    frames = []
    for path in sorted((cache / "pop").glob("*.csv")):
        d = date(int(path.stem[:4]), int(path.stem[4:6]), int(path.stem[6:]))
        if not start <= d <= end:
            continue
        with path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        try:
            frames.append(bundle.aggregate_pop_day(rows))
        except bundle.BundleError:
            continue
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def fetch_hub(
    start: date,
    end: date,
    *,
    allow_network: bool,
    key: str | None = None,
    today: date | None = None,
    cache: Path = HUB_CACHE,
) -> HubCoverage:
    """내장 데이터(+이미 받은 캐시)로 덮지 못하는 날을 허브 API로 보충합니다 (유동인구).

    호출이 오늘 남은 한도보다 많이 필요하면 받지 않고 내장 데이터로만 분석하도록 알립니다 (HUB_QUOTA).
    """
    today = today or date.today()
    last_day = today - timedelta(days=1)
    want = pd.date_range(start, min(end, last_day), freq="D").date
    cov = bundle.coverage()
    in_bundle = {d for d in want if cov and cov[0] <= d <= cov[1]}
    in_cache = {d for d in want if (cache / "pop" / f"{d:%Y%m%d}.csv").exists()}
    todo = [d for d in want if d not in in_bundle and d not in in_cache]
    left = calls_left_today("pop", today, cache)
    need = len(todo) * 7  # 하루치 688행 = 7회
    used = 0
    note = None
    if todo and allow_network and (key := key or hub_key()):
        if need > left:
            note = (
                f"보충 호출이 {need}회 필요해 오늘 남은 한도({left}회)를 넘습니다. 받은 데이터로만 분석합니다"
            )
        else:
            try:
                _, used = fetch_days("pop", todo, key, need, today=today, cache=cache)
            except (QuotaExceeded, HubError) as e:
                note = f"허브 보충을 멈췄습니다: {e}"
            in_cache = {d for d in want if (cache / "pop" / f"{d:%Y%m%d}.csv").exists()}
    elif todo:
        note = "인터넷이나 허브 키가 없어 내장 데이터로만 분석합니다"
    have = sorted(in_bundle | in_cache)
    missing = [d for d in want if d not in in_bundle and d not in in_cache]
    source = "bundled" if not in_cache - in_bundle else ("api" if not in_bundle else "mixed")
    return HubCoverage(
        coverage=(have[0], have[-1]) if have else None, days_missing=missing, source=source, calls_used=used,
        calls_left_today=calls_left_today("pop", today, cache), note=note,
    )  # fmt: skip
