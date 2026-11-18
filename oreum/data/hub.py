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
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from oreum.config import CACHE_DIR, mask_key, read_env
from oreum.data import bundle
from oreum.report import messages as msg

HUB_CACHE = CACHE_DIR / "hub"
PAGE = 100  # API가 허용하는 최대 행 수. 150 이상이면 HTTP 500
DAILY_QUOTA = 1000  # 데이터별 하루 호출 한도 기본값. 키마다 다르니 .env(설정 화면)에서 바꿈 → daily_quota()
QUOTA_STOP = 0.95  # 한도의 95%에서 멈춤
QUOTA_ENV = {"pop": "JEJU_HUB_QUOTA_POP", "bus": "JEJU_HUB_QUOTA_BUS"}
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
    # 읍면동 단위 외국인 단기체류 유동인구 (hub data/589) 가운데 중국만. 국가를 고르면 하루 43행(1회)
    "pop_cn": {
        "id": "hub:589",
        "api": "t18b1bttt8abaDt51b8aat85ttaa8t5b",
        "params": {"nationality": "중국"},
        "fields": ["baseDate", "nationality", "city", "emd", "visitPop"],
    },
    # 같은 589를 국가를 고르지 않고 받은 것 (국가 10종, 하루 약 410행 = 5회). 한도가 하루 10,000회로
    # 늘어 전체 기간을 받음 (2026-11-17). 명세 id는 중국만 받은 것과 겹치지 않게 따로 둠
    "pop_fs": {
        "id": "hub:589-all",
        "api": "t18b1bttt8abaDt51b8aat85ttaa8t5b",
        "params": {},
        "fields": ["baseDate", "nationality", "city", "emd", "visitPop"],
    },
    # 읍면동 단위 외국인 장기체류 유동인구 (hub data/590), 국가를 고르지 않음 (국가 40여 종, 하루 약 10회).
    # 한도가 하루 15,000회로 늘어 전체 기간을 받음 (2026-11-17). 내장에는 거주인구만 씀
    "pop_fl": {
        "id": "hub:590",
        "api": "1aabbD515b0t9ataDD055551D5b0t1t1",
        "params": {},
        "fields": ["baseDate", "nationality", "city", "emd", "resdPop", "workPop", "visitPop"],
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
                why = f"허브 서버가 응답하지 않았습니다 (응답 번호 {e.code}, 키 {mask_key(key)})"
                raise HubError(why) from None
        except (urllib.error.URLError, TimeoutError):
            if last:
                raise HubError(f"허브에 연결하지 못했습니다 (키 {mask_key(key)})") from None
        except (OSError, http.client.HTTPException, ValueError):
            # 응답 머리는 왔는데 본문을 읽다 끊기거나(IncompleteRead, 연결 끊김) 잘려서 JSON이 아닌 경우.
            # 전에는 잡지 않아 받기가 다시 부르지 않고 그대로 죽었음 (2026-11-18, 장기체류 외국인 받기)
            if last:
                raise HubError(f"허브 응답이 중간에 끊겼습니다 (키 {mask_key(key)})") from None
        time.sleep(waits[attempt])
    raise HubError("허브 호출 실패")


# ---------------------------------------------------------------- 하루 호출 수 기록


def _dir(cache: Path | None) -> Path:
    """캐시 폴더. 기본값은 부를 때의 HUB_CACHE.

    예전엔 기본값을 함수를 만들 때 굳혀(cache=HUB_CACHE) 시험이 이 PC의 실제 캐시를 읽었고, 허브에서
    2025년치를 받자 «캐시에 없다»를 전제한 시험이 실패했음 (2026-11-10). 시험은 conftest가 빈 폴더로 바꿈.
    """
    return HUB_CACHE if cache is None else cache


def _quota_path(cache: Path | None) -> Path:
    return _dir(cache) / "quota.json"


def calls_used_today(name: str, today: date | None = None, cache: Path | None = None) -> int:
    path = _quota_path(cache)
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get(str(today or date.today()), {}).get(name, 0))


def _add_calls(name: str, n: int, today: date, cache: Path | None) -> None:
    path = _quota_path(cache)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    day = data.setdefault(str(today), {})
    day[name] = int(day.get(name, 0)) + n
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def daily_quota(name: str) -> int:
    """이 PC의 허브 키가 받은 하루 호출 한도. .env(설정 «허브 하루 호출 한도»)에 없거나 이상하면 1,000회.

    예전엔 1,000회가 코드에 박혀 있어, 증량(예: 20,000회)이 승인돼도 950회에서 멈추고 경고했음 (2026-11-10).
    """
    raw = read_env(QUOTA_ENV.get(name, ""))
    try:
        value = int(str(raw).replace(",", "")) if raw else DAILY_QUOTA
    except ValueError:
        return DAILY_QUOTA
    return value if value > 0 else DAILY_QUOTA


def quota_stop(name: str) -> int:
    """오늘 이만큼 쓰면 멈춤 (한도의 95%)."""
    return int(daily_quota(name) * QUOTA_STOP)


def dataset_name(dataset_id: str) -> str | None:
    """명세 id(hub:583) → 받기 이름(pop). 날짜별로 받지 않는 데이터(정류소 정보 612)는 None."""
    return next((n for n, ds in DATASETS.items() if ds["id"] == dataset_id), None)


def calls_left_today(name: str, today: date | None = None, cache: Path | None = None) -> int:
    return max(0, quota_stop(name) - calls_used_today(name, today, cache))


def mark_used_up(name: str, today: date | None = None, cache: Path | None = None) -> None:
    """허브가 403·429로 거절하면 오늘 한도를 다 쓴 것으로 적음. 같은 날 다시 불러 또 거절당하지 않게.

    한도는 키 기준이라, 다른 폴더(다른 패키지)에서 이미 다 썼으면 이 폴더의 기록은 모름 (2026-11-10).
    """
    _add_calls(name, calls_left_today(name, today, cache), today or date.today(), cache)


# ---------------------------------------------------------------- 하루치 받기


def fetch_day(
    name: str,
    day: date,
    key: str,
    budget: list[int],
    cache: Path | None = None,
    waits: tuple[float, ...] = RETRY_WAITS,
) -> int | None:
    """하루치를 받아 CSV로 저장하고 행 수를 돌려줍니다. 예산이 모자라면 None (그날은 저장 안 함).

    waits는 서버 오류 때 다시 부르기 전 기다리는 초. 허브가 그날 자료를 못 내주는 경우(589의 2025-04~05는
    몇 번을 불러도 500)에는 짧게 주고 그날을 건너뜁니다 (scripts/hub_fetch.py --skip-errors).
    """
    ds = DATASETS[name]
    out = _dir(cache) / name / f"{day:%Y%m%d}.csv"
    rows: list[dict] = []
    number = 1
    while True:
        if budget[0] <= 0:
            return None
        params = {"startDate": f"{day:%Y%m%d}", "endDate": f"{day:%Y%m%d}", **ds["params"], "limit": PAGE,
                  "number": number}  # fmt: skip
        try:
            j = call(ds["api"], key, params, **({} if waits is RETRY_WAITS else {"waits": waits}))
        finally:
            budget[0] -= 1  # 실패한 호출도 예산에서 뺌
        rows.extend(j.get("data") or [])
        if not j.get("hasMore"):
            break
        number += 1
    total = j.get("totCnt")
    if total is not None and total != len(rows):
        raise HubError(f"{day}: 허브가 알려 준 행 수({total})와 받은 행 수({len(rows)})가 다릅니다")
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
    cache: Path | None = None,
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
            if (_dir(cache) / name / f"{d:%Y%m%d}.csv").exists():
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


def cached_pop(start: date, end: date, cache: Path | None = None) -> pd.DataFrame:
    """캐시에 있는 유동인구 원본 → 행정동·일 합계 (bundle과 같은 칼럼).

    내장 묶음과 같은 검사를 씁니다: 표가 이상한 날은 빼고, 칸이 빠진 행정동은 그날만 뺍니다.
    """
    frames = []
    for path in sorted((_dir(cache) / "pop").glob("*.csv")):
        d = date(int(path.stem[:4]), int(path.stem[4:6]), int(path.stem[6:]))
        if not start <= d <= end:
            continue
        with path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        try:
            frames.append(bundle.aggregate_pop_day(rows).frame)
        except bundle.BundleError:
            continue
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _have_text(cov: tuple[date, date] | None) -> str:
    return f"{cov[0]}~{cov[1]}" if cov else "없음"


def fetch_hub(
    start: date,
    end: date,
    *,
    allow_network: bool,
    key: str | None = None,
    today: date | None = None,
    cache: Path | None = None,
    wanted: Callable[[date], bool] | None = None,
) -> HubCoverage:
    """내장 데이터(+이미 받은 캐시)로 덮지 못하는 날을 허브 API로 보충합니다 (유동인구).

    호출이 오늘 남은 한도보다 많이 필요하면 받지 않고 내장 데이터로만 분석하도록 알립니다 (HUB_QUOTA).
    wanted를 주면 start~end 가운데 그 함수가 참인 날만 봅니다 (PlanCheck.wanted: 제주 전체 이례성은
    보는 기간과 예년 같은 기간만 씀). 나머지 날은 받지도, 모자란 날로 세지도 않습니다.
    """
    today = today or date.today()
    last_day = today - timedelta(days=1)
    want = [d for d in pd.date_range(start, min(end, last_day), freq="D").date if wanted is None or wanted(d)]
    cov = bundle.coverage()
    in_bundle = {d for d in want if cov and cov[0] <= d <= cov[1]}
    in_cache = {d for d in want if (_dir(cache) / "pop" / f"{d:%Y%m%d}.csv").exists()}
    todo = [d for d in want if d not in in_bundle and d not in in_cache]
    left = calls_left_today("pop", today, cache)
    need = len(todo) * 7  # 하루치 688행 = 7회
    used = 0
    note = None
    if todo and allow_network and (key := key or hub_key()):
        if need > quota_stop("pop"):
            note = msg.HUB_OVER_DAILY.format(need=need, stop=quota_stop("pop"))
        elif need > left:
            note = msg.HUB_LEFT_SHORT.format(need=need, left=left, have=_have_text(cov))
        else:
            try:
                _, used = fetch_days("pop", todo, key, need, today=today, cache=cache)
            except QuotaExceeded:
                mark_used_up("pop", today, cache)
                note = msg.HUB_REFUSED.format(quota=daily_quota("pop"), have=_have_text(cov))
            except HubError as e:
                note = msg.HUB_ERROR.format(why=e)
            in_cache = {d for d in want if (_dir(cache) / "pop" / f"{d:%Y%m%d}.csv").exists()}
    elif todo:
        note = "인터넷이나 허브 키가 없어 내장 데이터로만 분석합니다"
    have = sorted(in_bundle | in_cache)
    missing = [d for d in want if d not in in_bundle and d not in in_cache]
    source = "bundled" if not in_cache - in_bundle else ("api" if not in_bundle else "mixed")
    return HubCoverage(
        coverage=(have[0], have[-1]) if have else None, days_missing=missing, source=source, calls_used=used,
        calls_left_today=calls_left_today("pop", today, cache), note=note,
    )  # fmt: skip
