"""센터 CSV 반입 — profile_csv(폴더 → IngestManifest)와 center_panel(파일 → 표준 패널).

데이터 설계 9.2절, 도구(API) 설계 2.4절.
- 인코딩: BOM이 있으면 utf-8-sig, 아니면 utf-8, 안 되면 cp949 (ENCODING_GUESSED).
  전부 안 되면 «읽을 수 없는 파일».
- 식별: 헤더 집합이 spec_dict의 fingerprint를 포함하면 그 데이터. 칼럼 순서·대소문자·앞뒤 공백은 무시.
  못 알아본 파일은 사용자가 데이터와 칼럼을 직접 연결합니다 (map_unknown, match=user_mapped).
  명세에 없는 칼럼이 있으면 SCHEMA_CHANGED («센터 데이터가 갱신되었을 수 있습니다», 진행은 가능).
- 기간: 날짜 칼럼만 읽어 최소·최대. 계획의 받을 기간과 대조해 빠진 달(missing)을 만듭니다.
- **행 내용은 화면·로그에 내지 않습니다.** 원본은 복사하지 않고 경로에서 읽어 메모리 패널로만 만듭니다.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pandas as pd

from oreum.data import refs
from oreum.data.bundle import PANEL_COLUMNS
from oreum.schema.ingest import IngestFile, IngestManifest, MissingItem
from oreum.schema.plan import DimFilter, PlanCheck, PlanDraft
from oreum.schema.spec import SpecDataset
from oreum.spec import get_spec, load_spec, metric_column

ENCODINGS = ("utf-8", "cp949")
CITY_COLS = ("city_nm", "city")  # 법정동 이름과 함께 시를 적은 칼럼 (월평동처럼 두 시에 같은 이름이 있음)
BJD_NAME_COLS = ("bjd_nm", "bjd")
SYNTHETIC_MARK = "_가상"  # data/synthetic/의 파일 이름 표시 (화면·보고서에 «가상» 표시)


class IngestError(ValueError):
    """반입한 파일로 패널을 만들 수 없음 (지역 칼럼을 모름 등)."""


def _encoding(path: Path) -> tuple[str | None, bool]:
    """(인코딩, 추측 여부). 읽을 수 없으면 (None, False)."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", False
    for i, enc in enumerate(ENCODINGS):
        try:
            raw.decode(enc)
            return enc, i > 0
        except UnicodeDecodeError:
            continue
    return None, False


def _norm(col: str) -> str:
    return col.strip().lower()


def identify(header: list[str], prefer: list[str] | None = None) -> SpecDataset | None:
    """헤더 → 데이터. 여러 개가 맞으면 계획에 있는 것, 그다음 지문 칼럼이 많은 것."""
    have = {_norm(c) for c in header}
    hits = [d for d in load_spec() if d.source == "center" and {_norm(c) for c in d.fingerprint} <= have]
    if not hits:
        return None
    prefer = prefer or []
    return sorted(hits, key=lambda d: (d.id not in prefer, -len(d.fingerprint), d.id))[0]


def _date_col(ds: SpecDataset):
    return next(c for c in ds.columns if c.role == "date")


def _parse_dates(values: pd.Series, fmt: str | None) -> pd.Series:
    s = values.astype(str).str.strip()
    if fmt == "YYYYMM":
        return pd.to_datetime(s, format="%Y%m", errors="coerce")
    if fmt == "YYYYMMDD":
        return pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def _read(path: Path, encoding: str, usecols=None, column_map: dict[str, str] | None = None) -> pd.DataFrame:
    """CSV를 문자열로 읽고 칼럼 이름을 정리합니다. column_map(명세 → 파일)이 있으면 명세 이름으로 바꿉니다."""
    df = pd.read_csv(path, encoding=encoding, dtype=str, usecols=usecols)
    df.columns = [_norm(c) for c in df.columns]
    if column_map:
        df = df.rename(columns={_norm(v): k for k, v in column_map.items()})
    return df


def file_header(path: Path) -> list[str]:
    """화면의 칼럼 연결 표에 쓸 헤더만 (값은 읽지 않음). 읽을 수 없으면 빈 목록."""
    enc, _ = _encoding(path)
    return list(pd.read_csv(path, encoding=enc, nrows=0).columns) if enc else []


def required_columns(ds: SpecDataset) -> list[str]:
    """사용자가 직접 연결해야 하는 명세 칼럼: 지문 칼럼 (날짜·지역·지표가 모두 들어 있음)."""
    return list(ds.fingerprint)


def _structure_issues(header: list[str], ds: SpecDataset) -> list[str]:
    """명세에 없는 칼럼이 있으면 SCHEMA_CHANGED (센터 데이터가 갱신되었을 수 있음)."""
    known = {_norm(c.en) for c in ds.columns}
    return ["SCHEMA_CHANGED"] if {_norm(c) for c in header} - known else []


def profile_file(
    path: Path,
    prefer: list[str] | None = None,
    *,
    dataset_id: str | None = None,
    column_map: dict[str, str] | None = None,
) -> IngestFile | None:
    """파일 하나의 반입 기록. 읽을 수 없거나 어떤 데이터인지 모르면 None (unknown_files로).

    dataset_id·column_map을 주면 지문 대신 사용자가 연결한 대로 읽습니다 (match=user_mapped).
    """
    enc, guessed = _encoding(path)
    if enc is None:
        return None
    header = list(pd.read_csv(path, encoding=enc, nrows=0).columns)
    if dataset_id:
        ds = get_spec(dataset_id)
        column_map = {k: v for k, v in (column_map or {}).items() if v}
        if {_norm(v) for v in column_map.values()} - {_norm(c) for c in header}:
            return None
        if not set(required_columns(ds)) <= set(column_map):
            return None
    else:
        ds, column_map = identify(header, prefer), {}
    if ds is None:
        return None
    dcol = _date_col(ds)
    src = _norm(column_map.get(dcol.en, dcol.en))
    dates = _parse_dates(
        _read(path, enc, usecols=lambda c: _norm(c) == src, column_map=column_map)[dcol.en], dcol.format
    ).dropna()
    issues = ["ENCODING_GUESSED"] if guessed else []
    if not column_map:
        issues += _structure_issues(header, ds)
    if dates.empty:
        issues.append("EMPTY")
        covered = None
    else:
        end = dates.max()
        if ds.period == "M":
            end = end.to_period("M").end_time
        covered = (dates.min().date(), end.date())
    return IngestFile(
        path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), encoding=enc, dataset_id=ds.id,
        match="user_mapped" if column_map else "fingerprint", column_map=column_map, period_covered=covered,
        rows=len(dates), grade=ds.grade, issues=issues,
    )  # fmt: skip


def expected_months(plan: PlanDraft, check: PlanCheck) -> dict[str, list[str]]:
    """계획이 센터에서 받아야 하는 (데이터 → 달 목록 YYYY-MM)."""
    months = pd.period_range(check.fetch_range.start, check.fetch_range.end, freq="M").strftime("%Y-%m")
    return {d: list(months) for d in plan.dataset_ids if get_spec(d).source == "center"}


def profile_csv(folder: Path, plan: PlanDraft, check: PlanCheck) -> IngestManifest:
    """폴더의 *.csv를 식별하고, 계획에 필요한 달 중 빠진 달을 찾습니다."""
    files, unknown = [], []
    for path in sorted(Path(folder).glob("*.csv")):
        rec = profile_file(path, plan.dataset_ids)
        if rec is None:
            unknown.append(path.name)
        else:
            files.append(rec)
    return _manifest(files, unknown, plan, check)


def map_unknown(
    manifest: IngestManifest,
    folder: Path,
    name: str,
    dataset_id: str,
    column_map: dict[str, str],
    plan: PlanDraft,
    check: PlanCheck,
) -> IngestManifest:
    """모르는 파일 하나를 사용자가 고른 데이터·칼럼으로 연결해 반입 기록에 넣습니다.

    연결이 맞지 않으면(칼럼이 파일에 없음, 필수 칼럼 빠짐) IngestError.
    """
    rec = profile_file(Path(folder) / name, dataset_id=dataset_id, column_map=column_map)
    if rec is None:
        raise IngestError(f"{name}: 고른 칼럼으로 읽을 수 없습니다. 필수 칼럼을 모두 골라 주세요")
    unknown = [u for u in manifest.unknown_files if u != name]
    return _manifest([*manifest.files, rec], unknown, plan, check)


def _manifest(
    files: list[IngestFile], unknown: list[str], plan: PlanDraft, check: PlanCheck
) -> IngestManifest:
    have: dict[str, set[str]] = {}
    for f in files:
        if f.period_covered:
            months = pd.period_range(*f.period_covered, freq="M").strftime("%Y-%m")
            have.setdefault(f.dataset_id, set()).update(months)
    missing = [
        MissingItem(dataset_id=d, month=m)
        for d, months in expected_months(plan, check).items()
        for m in months
        if m not in have.get(d, set())
    ]
    return IngestManifest(files=files, missing=missing, unknown_files=unknown)


def is_synthetic(manifest: IngestManifest) -> bool:
    return bool(manifest.files) and all(SYNTHETIC_MARK in Path(f.path).stem for f in manifest.files)


def center_panel(
    manifest: IngestManifest, dataset_id: str, metric_id: str, filters: list[DimFilter] | None = None
) -> tuple[pd.DataFrame, int]:
    """반입한 파일 → 행정동·기간 합계 표준 패널. 돌려주는 두 번째 값은 행정동을 찾지 못한 행 수.

    법정동 데이터는 (시, 법정동 이름) → 행정동으로 합칩니다 (bjd_to_emd.csv).
    filters가 있으면 그 칸에 검색어가 든 행만 남기고, 업종 같은 다른 칼럼은 모두 더합니다.
    맞는 행이 하나도 없으면 IngestError (행 값은 문구에 넣지 않음).
    """
    ds = get_spec(dataset_id)
    value_col = metric_column(ds, metric_id)
    col = next(c for c in ds.columns if c.en == value_col)
    count_col = col.count_pair if col.role == "amount" else (value_col if col.role == "count" else None)
    dcol = _date_col(ds)
    frames = [
        _read(Path(f.path), f.encoding, column_map=f.column_map)
        for f in manifest.files
        if f.dataset_id == dataset_id
    ]
    if not frames:
        raise IngestError(f"{ds.name_ko} 파일이 없습니다")
    df = pd.concat(frames, ignore_index=True)
    for f in filters or []:
        if f.column not in df.columns:
            raise IngestError(f"{ds.name_ko} 파일에 거를 칸({f.column})이 없습니다")
        df = df[df[f.column].fillna("").str.contains(f.contains.strip(), regex=False)]
        if df.empty:
            ko = next((c.ko for c in ds.columns if c.en == f.column), f.column)
            raise IngestError(f"{ko}에 «{f.contains}» 글자가 든 행이 없습니다. 검색어를 바꿔 주세요")

    emd = refs.emd()
    if ds.region_level == "emd":
        rcol = next(c.en for c in ds.columns if c.role == "region")
        df["emd_cd"] = df[rcol].str.strip()
    elif ds.region_level == "bjd":
        name_col = next((c for c in BJD_NAME_COLS if c in df.columns), None)
        city_col = next((c for c in CITY_COLS if c in df.columns), None)
        if name_col is None or city_col is None:
            raise IngestError(f"{ds.name_ko}에서 시·법정동 이름 칼럼을 찾지 못했습니다")
        m = refs.bjd_to_emd().set_index(["city", "bjd_nm"])["emd_nm"]
        keys = list(zip(df[city_col].str.strip(), df[name_col].str.strip(), strict=True))
        names = emd.set_index("emd_nm")["emd_cd"]
        df["emd_cd"] = [names.get(m.get(k)) if k in m.index else None for k in keys]
    else:
        raise IngestError(f"{ds.name_ko}는 읍면동으로 합칠 수 없는 단위({ds.region_level})입니다")
    unmapped = int(df["emd_cd"].isna().sum())
    df = df.dropna(subset=["emd_cd"])
    df["date"] = _parse_dates(df[dcol.en], dcol.format).dt.date
    df["value"] = pd.to_numeric(df[value_col], errors="coerce")
    df["count"] = pd.to_numeric(df[count_col], errors="coerce") if count_col else float("nan")
    g = df.groupby(["date", "emd_cd"], as_index=False).agg(
        value=("value", "sum"), count=("count", lambda s: s.sum() if s.notna().any() else None)
    )
    names = emd.set_index("emd_cd")["emd_nm"]
    panel = g.assign(
        period=ds.period, emd_nm=g["emd_cd"].map(names), metric_id=metric_id, source_id=ds.id, grade=ds.grade,
        synthetic=bool(is_synthetic(manifest)),
    )  # fmt: skip
    return panel[PANEL_COLUMNS].sort_values(["date", "emd_cd"]).reset_index(drop=True), unmapped


def months_text(items: list[MissingItem]) -> list[str]:
    """빠진 달 → «2026년 3월» 같은 화면 문구."""
    return [f"{int(i.month[:4])}년 {int(i.month[5:])}월" for i in items]


def covered_range(manifest: IngestManifest) -> tuple[date, date] | None:
    spans = [f.period_covered for f in manifest.files if f.period_covered]
    if not spans:
        return None
    return min(a for a, _ in spans), max(b for _, b in spans)
