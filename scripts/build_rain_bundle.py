"""기상청 ASOS 일강수를 받아 내장 파일(data/hub/rain_daily.csv.gz)로 만듭니다.

- 출처: 기상청 «지상(종관, ASOS) 일자료 조회서비스» (공공데이터포털 Open API, apis.data.go.kr)
- 관측소: data/ref/observatories.csv (제주·고산·성산·서귀포). 행정동 → 관측소는 emd_to_observatory.csv
- 키: .env의 DATA_GO_KR_KEY (일반 인증키 Decoding). 키는 화면·오류 문구에 남기지 않습니다.
- 호출: 관측소 × 연도마다 1회 (한 번에 999행까지). 2019~2026이면 약 32회.
- 빈 일강수(sumRn = "")는 강수 없음으로 0mm. 받은 날 수가 기간 일수와 다르면 그 묶음은 저장하지 않습니다.
- 센터 PC에서는 부르지 않습니다 (내장 데이터 또는 센터 5-02 일일 날씨). 개발 PC에서 한 번 돌려 내장합니다.

사용 예:
    uv run python scripts/build_rain_bundle.py --start 2019-01-01 --end 2026-11-03
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from oreum.config import read_env  # noqa: E402
from oreum.data.bundle import MANIFEST_FILE, RAIN_FILE  # noqa: E402

URL = "https://apis.data.go.kr/1360000/AsosDalyInfoService/getWthrDataList"
OUT = ROOT / "data" / "hub"
STATIONS = ROOT / "data" / "ref" / "observatories.csv"


class RainError(RuntimeError):
    pass


def call(key: str, stn: str, start: date, end: date) -> list[dict]:
    """한 관측소·기간 (최대 999일). 5xx·시간 초과는 2·4초 쉬고 2번 더, 그 밖의 오류는 바로 멈춤."""
    q = {
        "serviceKey": key, "pageNo": 1, "numOfRows": 999, "dataType": "JSON", "dataCd": "ASOS",
        "dateCd": "DAY", "startDt": start.strftime("%Y%m%d"), "endDt": end.strftime("%Y%m%d"), "stnIds": stn,
    }  # fmt: skip
    url = f"{URL}?{urllib.parse.urlencode(q)}"
    for wait in (2, 4, None):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                body = json.loads(r.read().decode("utf-8"))
            break
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            if wait is None or (code is not None and code < 500):
                msg = f"관측소 {stn} {start}~{end}: {type(e).__name__} {code or ''}".strip()
                raise RainError(msg) from None
            time.sleep(wait)
    head = body["response"]["header"]
    if head["resultCode"] != "00":
        raise RainError(f"관측소 {stn} {start}~{end}: {head['resultCode']} {head['resultMsg']}")
    items = body["response"]["body"]["items"]["item"]
    return [
        {"date": it["tm"], "stn_id": str(it["stnId"]), "rain_mm": float(it["sumRn"] or 0.0)} for it in items
    ]


def fetch(key: str, stations: list[str], start: date, end: date) -> tuple[pd.DataFrame, int]:
    rows, calls = [], 0
    for stn in stations:
        for year in range(start.year, end.year + 1):
            a, b = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
            got = call(key, stn, a, b)
            calls += 1
            if len(got) != (b - a).days + 1:
                raise RainError(f"관측소 {stn} {year}: {len(got)}일 (기대 {(b - a).days + 1}일)")
            rows += got
    return pd.DataFrame(rows), calls


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--start", type=date.fromisoformat, default=date(2019, 1, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    args = ap.parse_args()
    key = read_env("DATA_GO_KR_KEY")
    if not key:
        sys.exit(".env에 DATA_GO_KR_KEY가 없습니다 (공공데이터포털 일반 인증키)")
    stations = pd.read_csv(STATIONS, dtype={"stn_id": str})["stn_id"].tolist()
    try:
        df, calls = fetch(key, stations, args.start, args.end)
    except RainError as e:
        sys.exit(f"받지 못했습니다: {str(e).replace(key, '***')}")
    df = df.sort_values(["date", "stn_id"]).reset_index(drop=True)

    buf = io.StringIO()
    df.to_csv(buf, index=False, lineterminator="\n")
    with (OUT / RAIN_FILE).open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(buf.getvalue().encode("utf-8"))
    path = OUT / MANIFEST_FILE
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    manifest["rain"] = {
        "name_ko": "기상청 ASOS 일강수",
        "source": "기상청 지상(종관, ASOS) 일자료 조회서비스 (공공데이터포털 Open API)",
        "file": RAIN_FILE,
        "stations": stations,
        "start": df["date"].min(),
        "end": df["date"].max(),
        "rows": len(df),
        "wet_days_ge_1mm": int((df["rain_mm"] >= 1.0).sum()),
    }
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{RAIN_FILE}: {manifest['rain']['start']} ~ {manifest['rain']['end']}, 관측소 {len(stations)}곳, "
          f"{len(df)}행, 호출 {calls}회")  # fmt: skip


if __name__ == "__main__":
    main()
