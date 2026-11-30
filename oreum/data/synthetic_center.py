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


# ---------------------------------------------------------------- 21개 센터 데이터 전부 (2026-11-08)
# 명세(spec_dict.json)의 칼럼 역할(date·region·dim·count·amount·value)대로 채우는 일반 생성기.
# 실제 사용자와 같은 경로(CSV 폴더 → profile_csv → center_panel)를 시험하려고 진짜 파일로 씁니다.
# 시험 범위와 이상 파일 목록: docs/센터_CSV_시험.md

CITY_OF = {"제주시": "5011", "서귀포시": "5013"}
DIM_VALUES = {  # 칼럼 이름 → 고를 값. 행 수가 커지지 않게 몇 개만
    "province": ["제주특별자치도"],
    "sido": ["제주특별자치도"],
    "area_type": ["도심", "읍면"],
    "market_type": ["음식", "숙박", "소매"],
    "user_type": ["내국인", "외국인"],
    "tour_type": ["관광객", "도민"],
    "age_group": ["20대", "40대", "60대"],
    "age": ["20대", "40대", "60대"],
    "gender": ["M", "F"],
    "sex": ["M", "F"],
    "week": ["평일", "주말"],
    "time": ["00-06", "06-12", "12-18", "18-24"],
    "nationality": ["CHN", "USA", "JPN"],
    "resd": ["제주", "서울", "경기"],
    "zip_code": ["63000", "63100", "63500"],
    "card_cd": ["01", "02"],
    "card_nm": ["가카드", "나카드"],
    "induty": ["음식점", "소매점"],
    "mrkt_nm": ["", "동문시장"],
    "sale_buy_code": ["구매", "판매"],
    "wastebag_type": ["일반", "음식물"],
    "request_type": ["방문", "인터넷"],
    "pay_type": ["카드", "현금"],
    "state": ["완료"],
    "waste_first_type": ["가구"],
    "waste_second_type": ["의자", "책상"],
    "waste_third_type": ["소형"],
    "size": ["소", "중"],
}
CARD_BIZ = [("C01", "한식"), ("C02", "카페"), ("C03", "편의점"), ("C04", "숙박"), ("C05", "주유소")]
MENU = [
    ("M1", "식사", "M11", "국밥", "M111", "돼지국밥", "M1111", "돼지국밥"),
    ("M2", "음료", "M21", "커피", "M211", "아메리카노", "M2111", "아메리카노"),
]
ROWS_PER_CELL = 4  # (지역, 기간)마다 범주 조합을 몇 줄 만들지
SCALE = {"card": 9_000.0, "pos": 1_500.0, "pop": 1.0, "other": 300.0}  # 방문 1명당 값
TICKET = (8_000, 40_000)  # 건당 금액


def _family(ds) -> str:
    m = ds.metrics[0]
    return "card" if m.startswith("card") else "pos" if m.startswith(("pos", "unit")) else (
        "pop" if m.startswith("pop") else "other")  # fmt: skip


def center_filename(ds_id: str, ym: str) -> str:
    ds = get_spec(ds_id)
    name = ds.name_ko.replace(" ", "_").replace("(", "").replace(")", "")
    return f"{ds_id.split(':')[1]}_{name}_{ym}{'_가상'}.csv"


def _regions(ds) -> pd.DataFrame:
    """이 데이터가 쓰는 지역 표: emd_nm(값을 빌려 올 행정동), city, 그리고 파일에 쓸 지역 값들."""
    emd = refs.emd()[["emd_cd", "emd_nm", "city"]]
    if ds.region_level == "bjd":
        b = bjd_codes().rename(columns={"emd_nm": "emd_nm"})
        b["share"] = 1.0 / b.groupby("emd_nm")["bjd_nm"].transform("count")
        return b
    out = emd.copy()
    out["share"] = 1.0
    if ds.id == "center:5-04":  # 대형폐기물 현황_제주시: 제주시만
        out = out[out["city"] == "제주시"]
    return out


def _dim_value(col: str, rng, region: pd.Series, ym: str) -> str:
    if col in DIM_VALUES:
        return str(rng.choice(DIM_VALUES[col]))
    if col in ("city", "city_nm", "gungu", "city_name", "dstrct_se"):
        return region["city"]
    if col == "city_cd":
        return CITY_OF[region["city"]]
    if col in ("emd_nm",):
        return region["emd_nm"]
    if col == "bjd_nm":
        return region["bjd_nm"]
    if col in ("kedcd", "biz_num", "trans_biz_num"):
        return f"{rng.integers(10**9, 10**10)}"
    if col in ("ent_nm", "trans_nm"):
        return f"가상기업{rng.integers(1, 50)}"
    if col == "trans_rate":
        return f"{rng.uniform(0.01, 0.9):.3f}"
    if col == "report_year":
        return ym[:4]
    if col == "expected_date":
        return ym + "15"
    return "기타"


def make_center(ds_id: str, months: list[str], seed: int) -> dict[str, pd.DataFrame]:
    """센터 데이터 하나의 가상 CSV 표 → {'YYYYMM': 그달 표}. 칼럼은 명세 순서 그대로, 값은 모두 문자열."""
    ds = get_spec(ds_id)
    if ds_id == POS_ID:  # 외식업 포스는 업종 코드표까지 맞춘 전용 생성기 (시연 S-02)
        # 첫 달부터 마지막 달까지 이어서 만들고 달라는 달만 남김: 떨어진 달 목록(예: 올해와 전년 상반기)을
        # 주면 «첫 달부터 연속 N개월»로 엉뚱한 달을 만들었음 (2026-11-16)
        first, last = (pd.Period(f"{m[:4]}-{m[4:]}", "M") for m in (months[0], months[-1]))
        made = make_pos(str(first), (last - first).n + 1, seed)
        return {ym: df for ym, df in made.items() if ym in set(months)}
    fam = _family(ds)
    first = pd.Period(f"{months[0][:4]}-{months[0][4:]}", "M").start_time.date()
    last = pd.Period(f"{months[-1][:4]}-{months[-1][4:]}", "M").end_time.date()
    daily = make_panel(SynthConfig(start=first, days=(last - first).days + 1), seed).panel
    daily["date"] = pd.to_datetime(daily["date"])
    visits = daily.set_index(["date", "emd_nm"])["value"]
    rng = np.random.default_rng(np.random.SeedSequence([seed, sum(map(ord, ds_id))]))
    regions = _regions(ds)
    dcol = next(c for c in ds.columns if c.role == "date")
    out: dict[str, pd.DataFrame] = {}
    for ym in months:
        p = pd.Period(f"{ym[:4]}-{ym[4:]}", "M")
        days = [p.start_time] if ds.period == "M" else list(pd.date_range(p.start_time, p.end_time, freq="D"))
        rows = []
        for day in days:
            for _, reg in regions.iterrows():
                if ds.period == "M":
                    base = visits.loc[(slice(p.start_time, p.end_time), reg["emd_nm"])].sum()
                else:
                    base = visits.get((day, reg["emd_nm"]), 0.0)
                base = float(base) * reg["share"] * SCALE[fam]
                parts = rng.dirichlet(np.full(ROWS_PER_CELL, 2.0))
                for part in parts:
                    rows.append(_row(ds, rng, reg, ym, day, base * part))
        df = pd.DataFrame(rows)[[c.en for c in ds.columns]].drop_duplicates()  # 집계표엔 똑같은 행이 없음
        df[dcol.en] = df[dcol.en].astype(str)
        out[ym] = df
    return out


def _row(ds, rng, reg: pd.Series, ym: str, day, value: float) -> dict[str, str]:
    row: dict[str, str] = {}
    ticket = rng.uniform(*TICKET)
    cnt = max(1, round(value / ticket)) if value > 0 else 0
    biz = CARD_BIZ[rng.integers(len(CARD_BIZ))]
    menu = MENU[rng.integers(len(MENU))]
    for c in ds.columns:
        en = c.en
        if c.role == "date":
            row[en] = ym if c.format == "YYYYMM" else day.strftime("%Y%m%d")
        elif c.role == "region":
            if ds.region_level == "bjd":
                row[en] = reg["bjd_cd"] if en.endswith("_cd") else reg["bjd_nm"]
            else:
                row[en] = reg["emd_cd"] if en.endswith("_cd") else reg["emd_nm"]
        elif c.role == "count":
            row[en] = str(cnt if "user" not in en else max(1, round(cnt * 0.7)))
        elif c.role == "amount":
            row[en] = str(round(cnt * ticket))
        elif c.role == "value":
            row[en] = str(round(ticket)) if en == "unit_price" else (
                str(rng.choice([10, 20, 50])) if en == "wastebag_liter" else str(round(value)))  # fmt: skip
        elif en in ("biz_cd", "market_cd"):
            row[en] = biz[0]
        elif en == "biz_nm":
            row[en] = biz[1]
        elif en.startswith("menu_"):
            keys = ["menu_large_cd", "menu_large_nm", "menu_mid_cd", "menu_mid_nm", "menu_small_cd",
                    "menu_small_nm", "menu_sub_cd", "menu_sub_nm"]  # fmt: skip
            row[en] = menu[keys.index(en)]
        elif en == "pt_year":
            row[en] = ym[:4]
        elif en == "pt_month":
            row[en] = str(int(ym[4:]))
        else:
            row[en] = _dim_value(en, rng, reg, ym)
    return row


# 팀원용 시험 CSV는 BOM 붙은 UTF-8: 한국어 윈도우 엑셀은 BOM이 없으면 cp949로 읽어 한글이 깨짐 (2026-11-09).
# 앱은 BOM 있든 없든 똑같이 읽음 (A8).
CSV_ENC = "utf-8-sig"


def write_center(out_dir: Path, ds_id: str, months: list[str], seed: int) -> list[Path]:
    """달마다 CSV 하나. UTF-8(BOM), 영어 칼럼명 (센터 화면에서 받는 모양)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for ym, df in make_center(ds_id, months, seed).items():
        path = out_dir / center_filename(ds_id, ym)
        df.to_csv(path, index=False, encoding=CSV_ENC, lineterminator="\n")
        paths.append(path)
    return paths


# ---------------------------------------------------------------- 이상 파일 (docs/센터_CSV_시험.md 표의 번호)
# 정상 가상 CSV 폴더를 받아 한 가지씩 망가뜨립니다. 시험(test_center_anomaly)과 팀원용 묶음(gen_center_csv)이
# 같은 함수를 씁니다. 기대: "block"(분석 전에 막힘) | "note"(알리고 진행, 메모에 그 말이 듦)
# | "silent"(조용히 처리)
NL = "\n"


def _csvs(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.csv"))


def _edit(path: Path, fn) -> None:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    fn(df).to_csv(path, index=False, encoding=CSV_ENC, lineterminator=NL)


def _value_col(ds_id: str) -> str:
    from oreum.spec import metric_column

    ds = get_spec(ds_id)
    return metric_column(ds, ds.metrics[0])


def _region_col(ds_id: str) -> str:
    return next(c.en for c in get_spec(ds_id).columns if c.role == "region")


def _date_col(ds_id: str):
    return next(c for c in get_spec(ds_id).columns if c.role == "date")


def _set_rows(col: str, value: str, every: int):
    def fn(df):
        df.loc[df.index[::every], col] = value
        return df

    return fn


def _a1(folder, ds_id):
    _csvs(folder)[0].write_bytes(b"")


def _a2(folder, ds_id):
    p = _csvs(folder)[0]
    p.write_text(p.read_text(encoding=CSV_ENC).splitlines()[0] + NL, encoding=CSV_ENC)


def _a3(folder, ds_id):
    (folder / "센터에서_받은_엑셀.csv").write_bytes(b"PK" + bytes([3, 4]) + bytes(range(256)) * 4)


def _a4(folder, ds_id):
    for p in _csvs(folder):
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
        df.to_csv(p, index=False, sep="\t", encoding=CSV_ENC, lineterminator=NL)


def _a5(folder, ds_id):
    ko = {c.en: c.ko for c in get_spec(ds_id).columns}
    for p in _csvs(folder):
        _edit(p, lambda df: df.rename(columns=ko))


def _a9(folder, ds_id):
    """마지막 파일의 여덟 줄마다 값이 하나 더 붙음 (칸 수가 맞지 않는 줄: 읽을 때 버려짐)."""
    p = _csvs(folder)[-1]
    lines = p.read_text(encoding=CSV_ENC).split(NL)
    out = [ln + ",9" if i and ln and i % 8 == 0 else ln for i, ln in enumerate(lines)]
    p.write_bytes(NL.join(out).encode(CSV_ENC))


def _a8(folder, ds_id):
    for p in _csvs(folder):
        p.write_bytes(p.read_text(encoding=CSV_ENC).encode("cp949"))


def _b1(folder, ds_id):
    col = _value_col(ds_id)
    for p in _csvs(folder):
        _edit(p, lambda df: df.assign(**{col: pd.to_numeric(df[col]).map(lambda v: f"{v:,.0f}")}))


def _b2(folder, ds_id):
    _edit(_csvs(folder)[-1], _set_rows(_value_col(ds_id), "", every=9))


def _b2_half(folder, ds_id):
    for p in _csvs(folder):
        _edit(p, _set_rows(_value_col(ds_id), "NULL", every=1))


def _b3(folder, ds_id):
    _edit(_csvs(folder)[-1], _set_rows(_value_col(ds_id), "*", every=11))


def _b4(folder, ds_id):
    _edit(_csvs(folder)[-1], _set_rows(_value_col(ds_id), "확인중", every=13))


def _b5(folder, ds_id):
    col = _value_col(ds_id)

    def fn(df):
        idx = df.index[::17]
        df.loc[idx, col] = "-" + df.loc[idx, col]
        return df

    _edit(_csvs(folder)[-1], fn)


def _b6(folder, ds_id):
    col = _value_col(ds_id)

    def fn(df):
        df[col] = (pd.to_numeric(df[col]) * 500).round().astype("int64").astype(str)
        return df

    _edit(_csvs(folder)[-1], fn)


def _c1(folder, ds_id):
    dcol = _date_col(ds_id)

    def fn(df):
        v = df[dcol.en]
        day = ("-" + v.str[6:8]) if dcol.format == "YYYYMMDD" else ""
        df[dcol.en] = v.str[:4] + "-" + v.str[4:6] + day
        return df

    for p in _csvs(folder):
        _edit(p, fn)


def _c2(folder, ds_id):
    _edit(_csvs(folder)[-1], _set_rows(_date_col(ds_id).en, "상반기", every=10))


def _c4_same(folder, ds_id):
    p = _csvs(folder)[-1]
    (folder / (p.stem + "_복사본.csv")).write_bytes(p.read_bytes())


def _c4_diff(folder, ds_id):
    p = _csvs(folder)[-1]
    q = folder / (p.stem + "_다시받음.csv")
    q.write_bytes(p.read_bytes())
    _edit(q, _set_rows(_value_col(ds_id), "1", every=3))


def _c5(folder, ds_id):
    _edit(_csvs(folder)[-1], lambda df: pd.concat([df, df.iloc[:25]], ignore_index=True))


def _c6(folder, ds_id):
    region = _link_col(ds_id)

    def fn(df):
        total = df.iloc[:1].copy()
        total[region] = "합계"
        return pd.concat([df, total], ignore_index=True)

    for p in _csvs(folder):
        _edit(p, fn)


def _link_col(ds_id: str) -> str:
    """지역을 행정동에 잇는 데 실제로 쓰는 칸: 법정동 데이터는 이름 칸(bjd_nm·bjd), 그 밖은 지역 칸."""
    cols = {c.en for c in get_spec(ds_id).columns}
    return next((c for c in ("bjd_nm", "bjd") if c in cols), _region_col(ds_id))


def _d1(folder, ds_id):
    _edit(_csvs(folder)[-1], _set_rows(_link_col(ds_id), "제주시 기타", every=8))


def _d2(folder, ds_id):
    col = _region_col(ds_id)
    for p in _csvs(folder):
        _edit(p, lambda df: df.assign(**{col: df[col] + "00"}))


def _d3(folder, ds_id):
    col = _region_col(ds_id)
    names = refs.emd().set_index("emd_cd")["emd_nm"]
    for p in _csvs(folder):
        _edit(p, lambda df: df.assign(**{col: df[col].map(lambda v: f"제주특별자치도 {names.get(v, v)}")}))


ANOMALIES = {  # 이름 → (설명, 기대, 메모·막힘 문구에 들어야 할 말, 망가뜨리기, 맞는 데이터)
    "A1_빈파일": ("한 달 파일이 0바이트", "note", "", _a1, "any"),
    "A2_헤더만": ("한 달 파일에 헤더만 있음", "note", "", _a2, "any"),
    "A3_엑셀": ("엑셀 파일을 이름만 .csv로 바꿈", "note", "", _a3, "any"),
    "A4_탭구분": ("쉼표 대신 탭으로 구분", "silent", "", _a4, "any"),
    "A5_한글헤더": ("칼럼 이름이 명세의 한글 이름", "silent", "", _a5, "any"),
    "A9_칸남는줄": ("몇 줄에 값이 하나 더 붙음 (칸 수가 맞지 않음)", "note", "칸 수가 맞지 않는", _a9, "any"),
    "A8_cp949": ("cp949(한글 윈도우) 인코딩", "silent", "", _a8, "any"),
    "B1_쉼표숫자": ("숫자에 천 단위 쉼표 «1,234»", "silent", "", _b1, "any"),
    "B2_결측": ("값 일부가 빈칸", "note", "비어 있는", _b2, "any"),
    "B2_절반넘게결측": ("값이 모두 «NULL»", "block", "절반이 넘어", _b2_half, "any"),
    "B3_가림표시": ("값 일부가 «*»", "note", "가림 표시", _b3, "any"),
    "B4_글자": ("값 일부가 «확인중»", "note", "숫자가 아닌", _b4, "any"),
    "B5_음수": ("값 일부가 음수", "note", "음수", _b5, "any"),
    "B6_튀는값": ("마지막 달 값이 500배", "note", "배 넘게 큰 값", _b6, "any"),
    "C1_날짜표기": ("날짜가 «2024-01»·«2024-01-15»", "silent", "", _c1, "any"),
    "C2_날짜못읽음": ("날짜 일부가 «상반기»", "note", "날짜를 읽지 못한", _c2, "any"),
    "C4_같은파일두번": ("같은 달 파일을 두 번 넣음 (내용 같음)", "silent", "", _c4_same, "any"),
    "C4_같은달다른내용": ("같은 달 파일이 둘인데 내용이 다름", "block", "하나만 남겨", _c4_diff, "any"),
    "C5_중복행": ("똑같은 행 25개가 또 있음", "note", "똑같은 행", _c5, "any"),
    "C6_합계행": ("달마다 «합계» 행이 붙음", "note", "합계 행", _c6, "any"),
    "D1_모르는지역": ("지역 일부가 «제주시 기타»", "note", "행정동을 찾지 못한", _d1, "any"),
    "D2_코드10자리": ("행정동 코드가 10자리", "silent", "", _d2, "emd_code"),
    "D3_코드대신이름": ("행정동 코드 칸에 «제주특별자치도 애월읍»", "silent", "", _d3, "emd_code"),
}  # fmt: skip


def anomaly_fits(name: str, ds_id: str) -> bool:
    if ANOMALIES[name][4] == "emd_code":
        return get_spec(ds_id).region_level == "emd" and _region_col(ds_id).endswith("_cd")
    return True
