"""제주데이터허브 Open API에서 일별 데이터를 받아 날짜별 CSV로 쌓습니다.

- 한 번 호출에 최대 100행(limit)이라 하루치를 여러 페이지(number)로 나눠 받습니다.
- 이미 받은 날짜는 건너뛰므로, 한도에 걸려 멈춰도 다시 실행하면 이어서 받습니다.
- 하루 호출 한도(데이터별)를 넘지 않도록 --max-calls로 이번 실행의 호출 수를 제한합니다.
- 받는 함수는 oreum.data.hub에 있습니다 (앱의 보충과 같은 코드).

사용 예:
    python scripts/hub_fetch.py pop --start 2023-11-01 --end 2024-12-31 --max-calls 950
    python scripts/hub_fetch.py pop_cn --start 2023-07-01 --end 2026-08-31 --skip-errors
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oreum.data.hub import (  # noqa: E402
    DATASETS,
    HUB_CACHE,
    HubError,
    QuotaExceeded,
    _add_calls,
    calls_left_today,
    fetch_day,
    hub_key,
    mark_used_up,
)

CACHE = HUB_CACHE


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("dataset", choices=DATASETS)
    p.add_argument("--start", required=True, type=date.fromisoformat)
    p.add_argument("--end", required=True, type=date.fromisoformat)
    p.add_argument("--max-calls", type=int, default=950, help="이번 실행에서 쓸 최대 호출 수")
    p.add_argument("--newest-first", action="store_true", help="최근 날짜부터 받기")
    p.add_argument(
        "--skip-errors",
        action="store_true",
        help="허브가 못 내주는 날은 한 번만 다시 불러 보고 건너뜀 (파일을 만들지 않아 다음에 다시 시도)",
    )
    p.add_argument(
        "--quota",
        type=int,
        help="이 데이터의 승인된 하루 호출 한도. 설정 화면에는 내국인 유동인구 한도 칸만 있어, 외국인 자료는 "
        "증량이 승인돼도 1,000회로 보고 950회에서 멈췄음 (2026-11-17). 이 실행에만 적용",
    )
    a = p.parse_args()
    if a.quota:
        from oreum.data import hub

        hub.DAILY_QUOTA = a.quota

    key = hub_key()
    if not key:
        sys.exit(".env에 JEJU_HUB_KEY가 없습니다.")
    days = [a.start + timedelta(d) for d in range((a.end - a.start).days + 1)]
    if a.newest_first:
        days.reverse()
    todo = [d for d in days if not (CACHE / a.dataset / f"{d:%Y%m%d}.csv").exists()]
    print(f"{a.dataset}: 기간 {len(days)}일 중 남은 {len(todo)}일, 호출 예산 {a.max_calls}회", flush=True)

    left = calls_left_today(a.dataset)
    if a.max_calls > left:
        print(f"오늘 남은 한도가 {left}회라 예산을 {left}회로 줄입니다 (앱의 보충과 같은 기록 quota.json)")
        a.max_calls = left
    budget = [a.max_calls]
    done = empty = recorded = 0
    failed: list[date] = []
    waits = {"waits": (2,)} if a.skip_errors else {}
    try:
        for d in todo:
            try:
                n = fetch_day(a.dataset, d, key, budget, **waits)
            except HubError as e:
                if not a.skip_errors:
                    raise
                failed.append(d)
                print(f"  {d} 받지 못함: {e}", flush=True)
                n = -1
            # 하루치마다 오늘 쓴 호출에 더함. 예전엔 이 스크립트가 기록을 안 해
            # 앱이 남은 한도를 잘못 알았음 (2026-11-10)
            _add_calls(a.dataset, a.max_calls - budget[0] - recorded, date.today(), CACHE)
            recorded = a.max_calls - budget[0]
            if n is None:
                break
            if n < 0:
                continue
            done += 1
            empty += n == 0
            if done % 10 == 0:
                print(f"  {d} 까지 {done}일 저장, 남은 예산 {budget[0]}회", flush=True)
    except QuotaExceeded as e:
        mark_used_up(a.dataset)  # 같은 날 다시 불러 또 거절당하지 않게
        print(f"허브가 거절해 멈춤 ({e}): 오늘 한도를 다 썼거나 이 키에 데이터 권한이 없습니다", flush=True)
    finally:
        _add_calls(a.dataset, a.max_calls - budget[0] - recorded, date.today(), CACHE)
    used = a.max_calls - budget[0]
    print(f"끝: {done}일 저장(빈 날 {empty}), 남은 날 {len(todo) - done}일, 쓴 호출 {used}회", flush=True)
    if failed:
        print(f"허브가 못 내준 날 {len(failed)}일: {failed[0]} ~ {failed[-1]}", flush=True)


if __name__ == "__main__":
    main()
