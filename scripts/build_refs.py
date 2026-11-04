"""참조표 만들기 (data/ref/).

손으로 쓰는 표(emd, bjd_to_emd, observatories, synonyms, events)는 그대로 두고,
허브 버스 정류소 기본 정보(data/612)의 주소·좌표로 아래 표를 만듭니다.

- station_to_emd.csv   정류소 → 행정동 (주소로 찾고, 안 되면 가장 가까운 행정동)
- emd_centroid.csv     행정동 중심점 (정류소 좌표 평균)
- emd_adjacency.csv    인접 행정동 (서로 다른 행정동 정류소가 가까이 붙어 있으면 인접)
- emd_to_observatory.csv  행정동 → 가장 가까운 ASOS 관측소

사용 예:
    uv run python scripts/build_refs.py --fetch-stations   # 정류소 정보 받기 (호출 약 45회)
    uv run python scripts/build_refs.py                    # 캐시로 표만 다시 만들기
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path

from hub_fetch import CACHE, PAGE, QuotaExceeded, call, hub_key

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "data" / "ref"
STATION_API = "DD11ab6a6t11D16baaa1a2tD26ata161"
STATION_CACHE = CACHE / "station" / "stations.csv"
STATION_FIELDS = ["stationId", "stationName", "stationAddress", "longitude", "latitude"]

ADJ_KM = 1.5  # 서로 다른 행정동 정류소가 이 거리 안에 있으면 인접으로 봄
MISMATCH_KM = 6.0  # 자기 행정동 중심에서 이보다 멀고
MISMATCH_RATIO = 2.5  # 다른 행정동 중심보다 이 배수 이상 멀면 주소가 틀린 것으로 봄
# 섬은 정류소 거리로 이어지지 않으므로 뱃길로 연결되는 곳을 직접 적습니다.
MANUAL_ADJ = [("우도면", "성산읍"), ("우도면", "구좌읍")]
# 섬은 주소 없는 정류소가 많아 면 소재지 부근 좌표를 중심점으로 씁니다.
MANUAL_CENTROID = {"우도면": (33.5068, 126.9536), "추자면": (33.9549, 126.2995)}
# 섬은 이 범위 안의 정류소만 받습니다 (가까운 본섬 항구 정류소가 섬으로 잘못 가지 않게).
ISLAND_BOX = {
    "우도면": (33.485, 33.530, 126.935, 126.975),  # 위도 최소·최대, 경도 최소·최대
    "추자면": (33.900, 34.010, 126.250, 126.380),
}


def in_island(name: str, c: tuple[float, float]) -> bool:
    lat0, lat1, lon0, lon1 = ISLAND_BOX[name]
    return lat0 <= c[0] <= lat1 and lon0 <= c[1] <= lon1


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{path.relative_to(ROOT)}: {len(rows)}행")


def fetch_stations() -> None:
    key = hub_key()
    rows: list[dict] = []
    number = 1
    while True:
        j = call(STATION_API, key, {"limit": PAGE, "number": number})
        rows.extend(j.get("data") or [])
        if not j.get("hasMore"):
            break
        number += 1
    if j.get("totCnt") is not None and j["totCnt"] != len(rows):
        raise SystemExit(f"totCnt {j['totCnt']} != 받은 행 {len(rows)}")
    STATION_CACHE.parent.mkdir(parents=True, exist_ok=True)
    with STATION_CACHE.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=STATION_FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"정류소 {len(rows)}개 저장 (호출 {number}회)")


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p = math.pi / 180
    a = (
        math.sin((lat2 - lat1) * p / 2) ** 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(a))


def build() -> None:
    emd = read_csv(REF / "emd.csv")
    by_name = {(e["city"], e["emd_nm"]): e for e in emd}
    bjd = {(b["city"], b["bjd_nm"]): b for b in read_csv(REF / "bjd_to_emd.csv")}
    stations = read_csv(STATION_CACHE)

    # 이름만 있는 주소("회수동 271-8")용: 시 구분 없이 이름이 하나뿐인 경우만
    emd_only = defaultdict(list)
    for (_, n), e in by_name.items():
        emd_only[n].append(e)
    bjd_only = defaultdict(list)
    for (_, n), b in bjd.items():
        bjd_only[n].append(b)

    def split_address(addr: str) -> tuple[str, str]:
        parts = (addr or "").split()
        if parts and parts[0] == "제주특별자치도":
            parts = parts[1:]
        if parts and parts[0] in ("제주시", "서귀포시"):
            return parts[0], parts[1] if len(parts) > 1 else ""
        return "", parts[0] if parts else ""

    # 1) 주소로 행정동 찾기. 분할 법정동(split=1)·주소 없음·리 단위만 있는 주소는 좌표로 정합니다.
    assigned: list[tuple[dict, dict | None, str, str]] = []
    for s in stations:
        city, token = split_address(s["stationAddress"])
        hit, method = None, "nearest"
        if city and (city, token) in by_name:
            hit, method = by_name[(city, token)], "address"
        elif city and (city, token) in bjd and bjd[(city, token)]["split"] == "0":
            hit, method = by_name[(city, bjd[(city, token)]["emd_nm"])], "address_bjd"
        elif not city and len(emd_only.get(token, [])) == 1:
            hit, method = emd_only[token][0], "address"
        elif not city and len(bjd_only.get(token, [])) == 1 and bjd_only[token][0]["split"] == "0":
            b = bjd_only[token][0]
            hit, method = by_name[(b["city"], b["emd_nm"])], "address_bjd"
        if hit is not None:
            city = hit["city"]
        assigned.append((s, hit, method, city))

    def coords(s: dict) -> tuple[float, float] | None:
        try:
            lat, lon = float(s["latitude"]), float(s["longitude"])
        except (TypeError, ValueError):
            return None
        if 126.0 < lat < 127.0 and 33.0 < lon < 34.1:  # 원본에 위도·경도가 뒤바뀐 정류소가 있음
            lat, lon = lon, lat
        return (lat, lon) if 33.0 < lat < 34.1 and 126.0 < lon < 127.0 else None

    # 2) 주소로 정한 정류소로 행정동 중심점 계산 (중앙값 — 주소가 틀린 정류소에 덜 흔들림)
    def centroids(items: list[tuple[dict, dict | None, str, str]]) -> dict[str, tuple[float, float, int]]:
        pts: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for s, hit, _, _ in items:
            c = coords(s)
            if hit and c:
                pts[hit["emd_cd"]].append(c)
        out = {}
        for cd, ps in pts.items():
            lats, lons = sorted(p[0] for p in ps), sorted(p[1] for p in ps)
            out[cd] = (lats[len(lats) // 2], lons[len(lons) // 2], len(ps))
        for e in emd:
            if e["emd_nm"] in MANUAL_CENTROID and e["emd_cd"] not in out:
                lat, lon = MANUAL_CENTROID[e["emd_nm"]]
                out[e["emd_cd"]] = (lat, lon, 0)
        return out

    centroid = centroids(assigned)

    def candidates(c: tuple[float, float], city: str = "") -> list[dict]:
        """좌표 c에 배정할 수 있는 행정동. 섬 안이면 그 섬만, 섬 밖이면 섬은 제외."""
        for name in ISLAND_BOX:
            if in_island(name, c):
                return [e for e in emd if e["emd_nm"] == name]
        return [
            e
            for e in emd
            if e["emd_cd"] in centroid and e["emd_nm"] not in ISLAND_BOX and (not city or e["city"] == city)
        ]

    # 주소와 좌표가 어긋난 정류소: 자기 행정동 중심에서 멀고(MISMATCH_KM 초과)
    # 다른 행정동 중심이 훨씬 가까우면(MISMATCH_RATIO배) 좌표 쪽 행정동으로 옮깁니다.
    moved = 0
    for i, (s, hit, _, _) in enumerate(assigned):
        c = coords(s)
        if not (hit and c):
            continue
        own = km(*c, *centroid[hit["emd_cd"]][:2])
        near = min(candidates(c), key=lambda e: km(*c, *centroid[e["emd_cd"]][:2]))
        near_km = km(*c, *centroid[near["emd_cd"]][:2])
        if near["emd_cd"] != hit["emd_cd"] and own > MISMATCH_KM and own > MISMATCH_RATIO * near_km:
            assigned[i] = (s, near, "address_mismatch", near["city"])
            moved += 1
    print(f"주소와 좌표가 어긋나 옮긴 정류소: {moved}개")
    centroid = centroids(assigned)

    # 3) 못 정한 정류소는 같은 시 안에서 가장 가까운 행정동 중심점으로
    rows = []
    for s, hit, method, city in assigned:
        c = coords(s)
        if hit is None and c:
            hit = min(candidates(c, city), key=lambda e: km(*c, *centroid[e["emd_cd"]][:2]))
        rows.append(
            {
                "station_id": s["stationId"],
                "station_name": s["stationName"],
                "emd_cd": hit["emd_cd"] if hit else "",
                "emd_nm": hit["emd_nm"] if hit else "",
                "method": method if hit else "unmatched",
                "lat": f"{c[0]:.6f}" if c else "",
                "lon": f"{c[1]:.6f}" if c else "",
            }
        )
    rows.sort(key=lambda r: (r["station_name"], r["station_id"]))
    write_csv(REF / "station_to_emd.csv", list(rows[0].keys()), rows)

    write_csv(
        REF / "emd_centroid.csv",
        ["emd_cd", "emd_nm", "lat", "lon", "n_stations"],
        [
            {
                "emd_cd": e["emd_cd"],
                "emd_nm": e["emd_nm"],
                "lat": f"{centroid[e['emd_cd']][0]:.5f}" if e["emd_cd"] in centroid else "",
                "lon": f"{centroid[e['emd_cd']][1]:.5f}" if e["emd_cd"] in centroid else "",
                "n_stations": centroid[e["emd_cd"]][2] if e["emd_cd"] in centroid else 0,
            }
            for e in emd
        ],
    )

    # 4) 인접: 서로 다른 행정동 정류소 사이 최소 거리가 ADJ_KM 미만
    pts: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for r in rows:
        c = coords({"latitude": r["lat"], "longitude": r["lon"]})
        if r["emd_cd"] and c:
            pts[r["emd_cd"]].append(c)
    cds = sorted(pts)
    pairs: dict[tuple[str, str], float] = {}
    for i, a in enumerate(cds):
        for b in cds[i + 1 :]:
            d = min(km(*p, *q) for p in pts[a] for q in pts[b])
            if d < ADJ_KM:
                pairs[(a, b)] = d
    name_to_cd = {e["emd_nm"]: e["emd_cd"] for e in emd}
    for x, y in MANUAL_ADJ:
        a, b = sorted((name_to_cd[x], name_to_cd[y]))
        pairs.setdefault((a, b), -1.0)
    cd_to_name = {e["emd_cd"]: e["emd_nm"] for e in emd}
    adj = []
    for (a, b), d in sorted(pairs.items()):
        method = "manual" if d < 0 else "station_distance"
        dist = "" if d < 0 else f"{d:.2f}"
        adj.append(
            {
                "emd_cd": a,
                "emd_nm": cd_to_name[a],
                "neighbor_cd": b,
                "neighbor_nm": cd_to_name[b],
                "min_station_km": dist,
                "method": method,
            }
        )
        adj.append(
            {
                "emd_cd": b,
                "emd_nm": cd_to_name[b],
                "neighbor_cd": a,
                "neighbor_nm": cd_to_name[a],
                "min_station_km": dist,
                "method": method,
            }
        )
    adj.sort(key=lambda r: (r["emd_cd"], r["neighbor_cd"]))
    write_csv(REF / "emd_adjacency.csv", list(adj[0].keys()), adj)

    # 5) 가장 가까운 ASOS 관측소
    obs = read_csv(REF / "observatories.csv")
    out = []
    for e in emd:
        if e["emd_cd"] not in centroid:
            continue
        lat, lon, _ = centroid[e["emd_cd"]]
        best = min(obs, key=lambda o: km(lat, lon, float(o["lat"]), float(o["lon"])))
        d = km(lat, lon, float(best["lat"]), float(best["lon"]))
        out.append(
            {
                "emd_cd": e["emd_cd"],
                "emd_nm": e["emd_nm"],
                "stn_id": best["stn_id"],
                "stn_nm": best["name"],
                "distance_km": f"{d:.1f}",
            }
        )
    write_csv(REF / "emd_to_observatory.csv", list(out[0].keys()), out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--fetch-stations", action="store_true", help="허브에서 정류소 정보를 새로 받기")
    a = p.parse_args()
    if a.fetch_stations or not STATION_CACHE.exists():
        try:
            fetch_stations()
        except QuotaExceeded as e:
            raise SystemExit(f"한도 또는 권한 문제로 멈춤: {e}") from e
    build()


if __name__ == "__main__":
    main()
