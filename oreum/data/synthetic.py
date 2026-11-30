"""가상 일별 패널 생성기 (노션 «골든셋 설계» 2장, «데이터 설계» 7장).

판정 시험(골든셋 E)에 쓰는 «정답을 아는» 패널과,
센터 가상 데이터(synthetic_center.py)의 바탕이 되는 방문 추이를 같은 엔진으로 만듭니다.
(설정, 시드)만으로 똑같은 패널이 다시 나오므로 패널 자체는 저장하지 않습니다.

값 = 지역 규모 × 요일 × 계절 × 도 전체 충격 × AR(1) 잡음 × 비 × 사전 추세 × (1 + 심은 효과)
난수는 효과·결측 설정과 상관없이 같은 순서로 뽑습니다. 그래서 같은 시드에서 효과만 바꾸면
사건 기간의 대상 지역 값만 정확히 (1 + 효과)배가 됩니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import NormalDist

import numpy as np
import pandas as pd

from oreum.data import refs
from oreum.data.bundle import PANEL_COLUMNS

# 규모: 허브 방문인구(2024-08~12, 43곳)의 행정동별 일평균 분포(중앙값 약 7.8만, 1만~32만)에 맞춘 로그정규.
SCALE_MEDIAN = 78_000
SCALE_SIGMA = 0.75
SCALE_RANGE = (8_000, 330_000)
WEEKEND_BOOST = (0.10, 0.40)  # 토·일 증가율, 지역마다 다름
SEASON_AMP = (0.05, 0.25)  # 여름·겨울 봉우리 크기
SEASON_PEAK_DOY = 215  # 8월 초. cos(2 × 연주기)라 2월 초에도 봉우리
COMMON_SD = 0.04  # 도 전체가 같이 움직이는 충격 (날씨·연휴)
COMMON_LOADING = (0.5, 1.5)
PHI = 0.5  # 일별 자기상관
NOISE_SD = 0.08  # 지역 잡음의 정상 분포 표준편차 (로그 척도)
HIGH_VAR_SD = 0.25  # 고변동 지역
RAIN_PROB = 0.30  # 관측소별 강수일 비율 (연 약 30%)
RAIN_EFFECT = -0.10  # 비 온 날 방문 −10%
RAIN_MM_MEAN = 8.0  # 비 온 날 강수량 (1mm + 지수분포)
PRETREND_DAYS = 182  # 사전 추세를 심는 기간 (사건 전 6개월)


@dataclass(frozen=True)
class Effect:
    """대상 지역의 사건 기간에 (1 + size)를 곱합니다. 시차 시행은 Effect를 여러 개 넣습니다."""

    targets: tuple[str, ...]  # 행정동 코드
    start: date
    days: int
    size: float = 0.0
    rain_only: bool = False  # 비 온 날에만 효과
    pretrend: float = 0.0  # 사건 전 182일 동안 0 → pretrend로 선형 증가, 이후 유지

    @property
    def end(self) -> date:
        return self.start + timedelta(days=self.days - 1)


@dataclass(frozen=True)
class SynthConfig:
    start: date = date(2023, 1, 2)
    days: int = 730
    effects: tuple[Effect, ...] = ()
    high_var: tuple[str, ...] = ()  # 잡음이 큰 지역 (소표본 기준선 근처 시험용)
    scales: dict[str, float] = field(default_factory=dict)  # 지역 규모를 직접 정할 때 (행정동 코드 → 일평균)
    missing_frac: float = 0.0  # (날짜, 지역) 행을 빼는 비율
    metric_id: str = "pop_visit"
    source_id: str = "hub:583"

    @property
    def end(self) -> date:
        return self.start + timedelta(days=self.days - 1)


@dataclass(frozen=True)
class SynthPanel:
    panel: pd.DataFrame  # 표준 패널 (bundle.PANEL_COLUMNS), synthetic=True
    rain: pd.DataFrame  # date, stn_id, rain_mm
    scales: dict[str, float]  # 행정동 코드 → 뽑힌 규모


def default_event(cfg: SynthConfig, target: str = "대정읍", days: int = 4, size: float = 0.0) -> Effect:
    """기본 사건: 마지막 해 한가운데, 대정읍 4일 (골든셋 E 기본 설정)."""
    start = cfg.start + timedelta(days=365 + 182)
    return Effect(targets=(refs.emd_code(target),), start=start, days=days, size=size)


def _ar1(rng: np.random.Generator, shape: tuple[int, int], sd: np.ndarray | float, phi: float) -> np.ndarray:
    """정상 AR(1). shape = (일수, 계열 수), sd는 정상 분포의 표준편차."""
    eps = rng.standard_normal(shape)
    out = np.empty(shape)
    out[0] = eps[0]
    k = np.sqrt(1 - phi**2)
    for t in range(1, shape[0]):
        out[t] = phi * out[t - 1] + k * eps[t]
    return out * sd


def _rain(rng: np.random.Generator, n_days: int, stations: list[str]) -> np.ndarray:
    """관측소별 강수량 (일수 × 관측소). 도 전체 공통 요인으로 관측소끼리 비가 같이 옵니다."""
    common = rng.standard_normal((n_days, 1))
    local = rng.standard_normal((n_days, len(stations)))
    z = 0.8 * common + 0.6 * local  # 분산 1
    wet = z > NormalDist().inv_cdf(1 - RAIN_PROB)
    amount = 1.0 + rng.exponential(RAIN_MM_MEAN - 1.0, (n_days, len(stations)))
    return np.where(wet, np.round(amount, 1), 0.0)


def make_panel(cfg: SynthConfig, seed: int) -> SynthPanel:
    """(설정, 시드) → 가상 일별 패널. 같은 입력이면 바이트 단위로 같은 결과."""
    emd = refs.emd()
    codes = list(emd["emd_cd"])
    n_r, n_t = len(codes), cfg.days
    dates = pd.date_range(cfg.start, periods=n_t, freq="D")
    streams = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(6)]
    r_scale, r_shape, r_common, r_noise, r_rain, r_missing = streams

    # 지역 특성 (규모·요일·계절·충격 민감도)
    drawn = np.clip(SCALE_MEDIAN * np.exp(SCALE_SIGMA * r_scale.standard_normal(n_r)), *SCALE_RANGE)
    scale = np.array([cfg.scales.get(c, s) for c, s in zip(codes, drawn, strict=True)])
    weekend = r_shape.uniform(*WEEKEND_BOOST, n_r)
    season_amp = r_shape.uniform(*SEASON_AMP, n_r)
    loading = r_shape.uniform(*COMMON_LOADING, n_r)

    is_weekend = np.asarray(dates.day_of_week >= 5)[:, None]
    doy = np.asarray(dates.day_of_year)[:, None]
    log_v = (
        np.log(scale)[None, :]
        + np.log1p(weekend[None, :] * is_weekend)
        + season_amp[None, :] * np.cos(4 * np.pi * (doy - SEASON_PEAK_DOY) / 365.25)
        + loading[None, :] * _ar1(r_common, (n_t, 1), COMMON_SD, PHI)
        + _ar1(r_noise, (n_t, n_r), np.where(np.isin(codes, cfg.high_var), HIGH_VAR_SD, NOISE_SD), PHI)
    )

    stations = sorted(set(refs.emd_to_observatory().values()))
    rain_mm = _rain(r_rain, n_t, stations)
    stn_col = [stations.index(refs.emd_to_observatory()[c]) for c in codes]
    wet = rain_mm[:, stn_col] >= 1.0  # rules.yaml rain.rain_mm
    mult = np.where(wet, 1 + RAIN_EFFECT, 1.0)

    day_idx = {d.date(): i for i, d in enumerate(dates)}
    col_idx = {c: j for j, c in enumerate(codes)}
    for e in cfg.effects:
        cols = [col_idx[c] for c in e.targets]
        s = (e.start - cfg.start).days
        if s < 0 or s + e.days > n_t:
            raise ValueError(f"사건 {e.start}~{e.end}이 패널 기간 {cfg.start}~{cfg.end} 밖입니다")
        if e.pretrend:
            ramp = np.clip((np.arange(n_t) - (s - PRETREND_DAYS)) / PRETREND_DAYS, 0, 1)
            mult[:, cols] *= (1 + e.pretrend * ramp)[:, None]
        ev = slice(day_idx[e.start], day_idx[e.start] + e.days)
        hit = wet[ev][:, cols] if e.rain_only else np.ones((e.days, len(cols)), bool)
        mult[ev, cols] *= np.where(hit, 1 + e.size, 1.0)

    value = np.round(np.exp(log_v) * mult, 2)
    keep = r_missing.random((n_t, n_r)) >= cfg.missing_frac
    t_i, r_i = np.nonzero(keep)
    names = dict(zip(emd["emd_cd"], emd["emd_nm"], strict=True))
    panel = pd.DataFrame(
        {
            "period": "D",
            "date": dates[t_i].date,
            "emd_cd": np.array(codes)[r_i],
            "emd_nm": [names[codes[j]] for j in r_i],
            "metric_id": cfg.metric_id,
            "value": value[t_i, r_i],
            "count": None,
            "source_id": cfg.source_id,
            "grade": "O",
            "synthetic": True,
        }
    )[PANEL_COLUMNS]
    rain = pd.DataFrame(
        {
            "date": np.repeat(dates.date, len(stations)),
            "stn_id": np.tile(stations, n_t),
            "rain_mm": rain_mm.ravel(),
        }
    )
    scales = dict(zip(codes, np.round(scale, 2).tolist(), strict=True))
    return SynthPanel(panel=panel, rain=rain, scales=scales)


def to_monthly(panel: pd.DataFrame) -> pd.DataFrame:
    """일 패널 → 월 패널 (값·건수 합계, date는 그달 1일). 일부 날만 있는 달도 그대로 합칩니다."""
    month = pd.to_datetime(panel["date"]).dt.to_period("M").dt.start_time.dt.date
    keys = ["emd_cd", "emd_nm", "metric_id", "source_id", "grade", "synthetic"]
    out = (
        panel.assign(date=month)
        .groupby(["date", *keys], as_index=False, sort=True)
        .agg(value=("value", "sum"), count=("count", lambda s: s.sum() if s.notna().any() else None))
        .assign(period="M")
    )
    return out[PANEL_COLUMNS]
