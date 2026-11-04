"""센터 가상 데이터 — 센터 화면에서 내려받는 CSV 모양을 흉내 냅니다 (노션 «데이터 설계» 7장).

칼럼명·순서·형·코드 체계는 명세서(spec_dict.json)를 그대로 따르고, 값은 synthetic.make_panel의 방문 추이에서
빌려 만듭니다. 값은 모두 지어낸 것이며 실제 센터 데이터와 무관합니다. 파일 이름에 «가상»을 붙이고,
읽어 들인 패널에는 synthetic=True를 답니다.

지금은 외식업 포스(center:1-19, 애월읍 외식업 시연 S-02)만 만듭니다.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from oreum.config import REF_DIR
from oreum.data import refs
from oreum.data.synthetic import SynthConfig, make_panel
from oreum.spec import get_spec

POS_ID = "center:1-19"
CITY_CD = {"제주시": "5011", "서귀포시": "5013"}  # 명세 1-19 city_cd
SPEND_PER_VISIT = 1_500  # 방문 1회당 외식 POS 매출(원). 규모만 그럴듯하게
TICKET_RANGE = (9_000, 45_000)  # 중분류별 건당 금액(원)
TXN_PER_STORE = (250, 900)  # 점포 하나의 월 이용건수
CATS_PER_BJD = (8, 45)  # 법정동마다 매출이 잡히는 소분류 수 (규모가 클수록 많음)
MONTH_NOISE_SD = 0.10
RARE_PER_BJD = (1, 3)  # 법정동마다 드문 업종 수
RARE_MONTHLY = (2.0, 15.0)  # 드문 업종의 월평균 이용건수


def pos_biz() -> pd.DataFrame:
    """외식업 업종 코드표 (명세서 «(참고표1) 업종코드표», 소분류 111개)."""
    return pd.read_csv(REF_DIR / "pos_biz.csv", dtype=str, encoding="utf-8")


def bjd_codes() -> pd.DataFrame:
    """법정동 → 가상 법정동코드 8자리 (시군구 4자리 + 일련번호).

    실제 코드가 아닙니다. 읽을 때는 이름(city, bjd_nm)으로 연결합니다.
    """
    df = refs.bjd_to_emd()[["city", "bjd_nm", "emd_nm"]].copy()
    seq = df.groupby("city").cumcount() + 1
    df["bjd_cd"] = [CITY_CD[c] + f"{n:02d}00" for c, n in zip(df["city"], seq, strict=True)]
    return df


def _months(start: str, n: int) -> list[date]:
    return [p.start_time.date() for p in pd.period_range(pd.Period(start, "M"), periods=n, freq="M")]


def make_pos(
    start: str, months: int, seed: int, scales: dict[str, float] | None = None
) -> dict[str, pd.DataFrame]:
    """외식업 포스 가상 데이터 → {'YYYYMM': 그달 CSV 표}. 같은 입력이면 같은 결과."""
    ms = _months(start, months)
    first, end = ms[0], pd.Period(ms[-1], "M").end_time.date()
    cfg = SynthConfig(start=first, days=(end - first).days + 1, scales=scales or {})
    daily = make_panel(cfg, seed).panel
    visits = (
        daily.assign(ym=pd.to_datetime(daily["date"]).dt.strftime("%Y%m"))
        .groupby(["ym", "emd_nm"])["value"]
        .sum()
    )

    rng = np.random.default_rng(np.random.SeedSequence([seed, 119]))
    bjd = bjd_codes()
    # 행정동 방문을 그 안의 법정동에 나눔 (법정동이 하나면 전부)
    bjd["share"] = 0.0
    for _, idx in bjd.groupby("emd_nm").groups.items():
        bjd.loc[idx, "share"] = rng.dirichlet(np.full(len(idx), 2.0))
    biz = pos_biz()
    mids = sorted(biz["biz_mid_cd"].unique())
    ticket_by_mid = dict(zip(mids, rng.uniform(*TICKET_RANGE, len(mids)), strict=True))
    ticket = biz["biz_mid_cd"].map(ticket_by_mid).to_numpy()
    popularity = rng.lognormal(0, 1.5, len(biz))

    # 법정동마다 매출이 잡히는 소분류와 그 비중 (기간 내내 같음). 규모가 큰 법정동일수록 업종이 많습니다.
    # 드문 업종(RARE_PER_BJD)은 달마다 건수가 몇 건뿐이라 '10 미만' 칸이 생깁니다 (골든셋 G-04·G-05).
    mean_visit = visits.groupby(level="emd_nm").mean()
    rank = pd.Series(bjd["share"] * bjd["emd_nm"].map(mean_visit)).rank(pct=True).to_numpy()
    cells = []  # (법정동 번호, 업종 번호, 비중, 점포당 월 건수, 드문 업종의 월평균 건수 또는 0)
    for i in range(len(bjd)):
        k = round(CATS_PER_BJD[0] + (CATS_PER_BJD[1] - CATS_PER_BJD[0]) * rank[i])
        w = popularity * rng.lognormal(0, 1.5, len(biz))
        order = np.argsort(-w)
        pick, rare = order[:k], order[k : k + rng.integers(*RARE_PER_BJD, endpoint=True)]
        per_store = rng.uniform(*TXN_PER_STORE, k + len(rare))
        cells += [(i, j, w[j] / w[pick].sum(), ps, 0.0) for j, ps in zip(pick, per_store, strict=False)]
        lam = rng.uniform(*RARE_MONTHLY, len(rare))
        cells += [(i, j, 0.0, ps, lm) for j, ps, lm in zip(rare, per_store[k:], lam, strict=True)]
    cells.sort(key=lambda c: (c[0], c[1]))
    b_i, z_i, wts, per_store, rare_lam = (np.array(x) for x in zip(*cells, strict=True))
    b_i, z_i = b_i.astype(int), z_i.astype(int)

    out = {}
    for m in ms:
        ym = m.strftime("%Y%m")
        emd_visit = bjd["emd_nm"].map(visits[ym]).fillna(0.0).to_numpy()
        noise = rng.lognormal(0, MONTH_NOISE_SD, len(b_i))
        amt = emd_visit[b_i] * bjd["share"].to_numpy()[b_i] * SPEND_PER_VISIT * wts * noise
        use_cnt = np.where(rare_lam > 0, rng.poisson(rare_lam), np.maximum(1, np.round(amt / ticket[z_i])))
        amt = np.where(rare_lam > 0, use_cnt * ticket[z_i] * noise, amt)
        sale_amt = np.round(amt).astype(np.int64)
        store_cnt = np.maximum(1, np.round(use_cnt / per_store)).astype(np.int64)
        use_cnt = use_cnt.astype(np.int64)
        has = use_cnt > 0  # 거래가 없던 달에는 행이 없음
        b = bjd.iloc[b_i[has]]
        z = biz.iloc[z_i[has]]
        out[ym] = pd.DataFrame(
            {
                "pt_year": str(m.year),
                "pt_month": str(m.month),
                "base_year_month": ym,
                "city_cd": b["city"].map(CITY_CD).to_numpy(),
                "city_nm": b["city"].to_numpy(),
                "bjd_cd": b["bjd_cd"].to_numpy(),
                "bjd_nm": b["bjd_nm"].to_numpy(),
                "biz_mid_cd": z["biz_mid_cd"].to_numpy(),
                "biz_mid_nm": z["biz_mid_nm"].to_numpy(),
                "biz_small_cd": z["biz_small_cd"].to_numpy(),
                "biz_small_nm": z["biz_small_nm"].to_numpy(),
                "sale_amt": sale_amt[has],
                "store_cnt": store_cnt[has],
                "use_cnt": use_cnt[has],
            }
        )[[c.en for c in get_spec(POS_ID).columns]]
    return out


def pos_filename(ym: str) -> str:
    return f"1-19_외식업_포스_이용_현황_{ym}_가상.csv"


def write_pos(
    out_dir: Path, start: str, months: int, seed: int, scales: dict[str, float] | None = None
) -> list[Path]:
    """달마다 CSV 하나 (센터 화면에서 1달 단위로 받는 것과 같게). UTF-8, 영어 칼럼명 (운영진 답변)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for ym, df in make_pos(start, months, seed, scales).items():
        path = out_dir / pos_filename(ym)
        df.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
        paths.append(path)
    return paths
