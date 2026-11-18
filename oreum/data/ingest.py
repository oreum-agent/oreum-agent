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

import contextvars
import hashlib
import io
import warnings
from datetime import date
from pathlib import Path

import pandas as pd

from oreum.data import refs
from oreum.data.bundle import PANEL_COLUMNS
from oreum.report import messages as msg
from oreum.schema.ingest import IngestFile, IngestManifest, MissingItem
from oreum.schema.plan import DimFilter, PlanCheck, PlanDraft
from oreum.schema.spec import SpecDataset
from oreum.spec import get_spec, load_spec, metric_column, series_ids, version_months

ENCODINGS = ("utf-8", "cp949")
CITY_COLS = ("city_nm", "city")  # 법정동 이름과 함께 시를 적은 칼럼 (월평동처럼 두 시에 같은 이름이 있음)
BJD_NAME_COLS = ("bjd_nm", "bjd")
SYNTHETIC_MARK = "_가상"  # data/synthetic/의 파일 이름 표시 (화면·보고서에 «가상» 표시)


class IngestError(ValueError):
    """반입한 파일로 패널을 만들 수 없음 (지역 칼럼을 모름 등)."""


def _norm(col: str) -> str:
    return col.strip().lower()


# 끌어다 놓은(업로드한) 파일은 디스크에 복사하지 않고 메모리에만 둡니다. 경로 자리에 «upload://해시/이름».
UPLOAD_PREFIX = "upload://"
_UPLOADS: dict[str, bytes] = {}  # 보관함을 정하지 않았을 때 쓰는 공용 자리 (시험·스크립트)
_STORE: contextvars.ContextVar[dict[str, bytes] | None] = contextvars.ContextVar("uploads", default=None)


def use_uploads(store: dict[str, bytes]) -> None:
    """이 실행(스레드)이 쓸 올린 파일 보관함을 정합니다. 앱은 화면(session)마다 제 보관함을 넘깁니다.

    공용 자리 하나에 두면 다른 브라우저 화면이 계획을 바꿀 때 내가 올린 파일이 지워졌음 (2026-11-11).
    화면의 session_state에 든 dict를 넘기므로, 화면이 닫히면 파일도 함께 사라집니다.
    """
    _STORE.set(store)


def _uploads() -> dict[str, bytes]:
    store = _STORE.get()
    return _UPLOADS if store is None else store


def add_upload(name: str, data: bytes) -> str:
    """업로드한 파일을 메모리에 두고, 반입 기록의 path로 쓸 이름을 돌려줍니다 (같은 내용이면 같은 이름)."""
    key = f"{UPLOAD_PREFIX}{hashlib.sha256(data).hexdigest()[:16]}/{Path(name).name}"
    _uploads()[key] = data
    return key


def clear_uploads() -> None:
    _uploads().clear()


def _bytes(path: str | Path) -> bytes:
    p = str(path)
    if p.startswith(UPLOAD_PREFIX):
        store = _uploads()
        if p not in store:
            raise IngestError(f"{p.rsplit('/', 1)[-1]}: 올린 파일이 지워졌습니다. 다시 올려 주세요")
        return store[p]
    return Path(path).read_bytes()


def file_name(path: str | Path) -> str:
    return str(path).rsplit("/", 1)[-1] if str(path).startswith(UPLOAD_PREFIX) else Path(path).name


def _encoding(path: str | Path) -> tuple[str | None, bool]:
    """(인코딩, 추측 여부). 읽을 수 없으면 (None, False)."""
    raw = _bytes(path)
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", False
    for i, enc in enumerate(ENCODINGS):
        try:
            raw.decode(enc)
            return enc, i > 0
        except UnicodeDecodeError:
            continue
    return None, False


def _sep(path: str | Path, encoding: str) -> str:
    """구분자: 첫 줄에 쉼표보다 탭·세미콜론이 많으면 그것 (A4)."""
    first = _bytes(path).decode(encoding, errors="replace").lstrip("﻿").splitlines()[:1]
    line = first[0] if first else ""
    return max((",", "\t", ";", "|"), key=line.count) if line else ","


def _ko_map(ds: SpecDataset, header: list[str]) -> dict[str, str] | None:
    """헤더가 명세의 한글 칼럼 이름이면 (명세 영어 이름 → 파일 칼럼) (A5). 지문 칼럼이 다 있어야 함."""
    by_ko = {c.ko.strip().replace(" ", ""): c.en for c in ds.columns}
    m = {by_ko[h.strip().replace(" ", "")]: h for h in header if h.strip().replace(" ", "") in by_ko}
    return m if set(ds.fingerprint) <= set(m) else None


# 센터가 실제로 내주는 파일의 칼럼 이름이 데이터 명세서(v12)와 다른 것 (데이터 → 명세 이름 → 실제 이름).
# 센터의 «예시데이터 및 컬럼확인용» 파일(2026-11-15 제공)과 대조해 찾았습니다. 두 이름을 모두 알아봅니다.
COLUMN_ALIASES: dict[str, dict[str, str]] = {
    "center:1-04": {"emd": "eupmyeondong"},
    "center:1-32": {"base_ymd": "base_date"},
}


def _alias_map(ds: SpecDataset, have: set[str]) -> dict[str, str] | None:
    """명세 이름 대신 실제 이름으로 온 칼럼이 있으면 (명세 이름 → 파일 칼럼). 지문 칼럼이 다 있어야 함."""
    m = {k: v for k, v in COLUMN_ALIASES.get(ds.id, {}).items() if k not in have and v in have}
    return m if m and {m.get(c, _norm(c)) for c in ds.fingerprint} <= have else None


def identify(header: list[str], prefer: list[str] | None = None) -> SpecDataset | None:
    """헤더 → 데이터. 여러 개가 맞으면 계획에 있는 것, 그다음 지문 칼럼이 많은 것."""
    return identify_map(header, prefer)[0]


def identify_map(
    header: list[str], prefer: list[str] | None = None
) -> tuple[SpecDataset | None, dict[str, str]]:
    """(데이터, 칼럼 연결). 영어 칼럼 이름으로 먼저, 안 되면 명세의 한글 이름으로 알아봅니다."""
    have = {_norm(c) for c in header}
    centers = [d for d in load_spec() if d.source == "center"]
    prefer = prefer or []

    def best(ds_list):
        return sorted(ds_list, key=lambda d: (d.id not in prefer, -len(d.fingerprint), d.id))[0]

    hits = [d for d in centers if {_norm(c) for c in d.fingerprint} <= have]
    if hits:
        return best(hits), {}
    alias = [(d, m) for d in centers if (m := _alias_map(d, have))]
    if alias:
        d = best([d for d, _ in alias])
        return d, dict(next(m for x, m in alias if x is d))
    ko = [(d, m) for d in centers if (m := _ko_map(d, header))]
    if ko:
        d = best([d for d, _ in ko])
        return d, dict(next(m for x, m in ko if x is d))
    return None, {}


def _date_col(ds: SpecDataset):
    return next(c for c in ds.columns if c.role == "date")


def _read(
    path: str | Path, encoding: str, usecols=None, column_map: dict[str, str] | None = None, sep: str = ","
) -> pd.DataFrame:
    """CSV를 문자열로 읽고 칼럼 이름을 정리합니다. column_map(명세 → 파일)이 있으면 명세 이름으로 바꿉니다.

    칸이 남는 줄(헤더보다 값이 많음)은 읽지 못해 버리고, 그 줄 수를 df.attrs["bad_lines"]에 남깁니다
    (전에는 세지 않아 조용히 사라졌음, 2026-11-11 설계 점검 B4). 칸이 모자란 줄(끝이 잘린 줄)은 버리지 않고
    빈칸으로 읽어, 뒤에서 값·날짜가 빈 행으로 세어집니다. 빈칸은 빈 문자열로 둡니다.

    index_col=False: 첫 자료 줄의 칸이 머리글보다 많으면 pandas가 첫 칸을 줄 이름으로 짐작해 모든 칼럼을
    한 칸씩 밀어 읽으므로 그 짐작을 끕니다 (2026-11-12, 줄 끝마다 쉼표가 붙은 파일을 통째로 못 읽었음).
    알고 남긴 것: 첫 자료 줄만 넘치면 그 줄은 버리지 않고 넘친 칸만 잘라 읽습니다 (파일당 한 줄)."""
    with warnings.catch_warnings(record=True) as caught:  # pandas는 버린 줄을 경고로만 알림
        warnings.simplefilter("always", pd.errors.ParserWarning)
        df = pd.read_csv(
            io.BytesIO(_bytes(path)), encoding=encoding, dtype=str, usecols=usecols, sep=sep,
            on_bad_lines="warn", keep_default_na=False, index_col=False,
        )  # fmt: skip
    bad = sum(
        str(w.message).count("Skipping line")
        for w in caught
        if issubclass(w.category, pd.errors.ParserWarning)
    )
    df.attrs["bad_lines"] = bad
    df.columns = [_norm(c) for c in df.columns]
    if column_map:
        df = df.rename(columns={_norm(v): k for k, v in column_map.items()})
    return df


def _header(path: str | Path, encoding: str, sep: str) -> list[str]:
    return list(pd.read_csv(io.BytesIO(_bytes(path)), encoding=encoding, nrows=0, sep=sep).columns)


def file_header(path: str | Path) -> list[str]:
    """화면의 칼럼 연결 표에 쓸 헤더만 (값은 읽지 않음). 읽을 수 없으면 빈 목록."""
    enc, _ = _encoding(path)
    if not enc:
        return []
    try:
        return _header(path, enc, _sep(path, enc))
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError):
        return []


def required_columns(ds: SpecDataset) -> list[str]:
    """사용자가 직접 연결해야 하는 명세 칼럼: 지문 칼럼 (날짜·지역·지표가 모두 들어 있음)."""
    return list(ds.fingerprint)


def _structure_issues(header: list[str], ds: SpecDataset) -> list[str]:
    """명세에 없는 칼럼이 있으면 SCHEMA_CHANGED (센터 데이터가 갱신되었을 수 있음)."""
    known = {_norm(c.en) for c in ds.columns}
    return ["SCHEMA_CHANGED"] if {_norm(c) for c in header} - known else []


# 반입하지 못한 파일의 까닭 (화면 문구는 report/messages.py GET_SKIPPED)
SkipReason = str  # "EMPTY_FILE" | "UNREADABLE" | "NO_HEADER"


def skip_reason(path: str | Path) -> SkipReason | None:
    """읽어 볼 수조차 없는 파일이면 그 까닭 (A1 빈 파일, A3 엑셀 등 글자가 아닌 파일). 읽을 수 있으면 None."""
    raw = _bytes(path)
    if not raw.strip():
        return "EMPTY_FILE"
    if raw[:4] in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0") or b"\x00" in raw[:2048]:
        return "UNREADABLE"
    enc, _ = _encoding(path)
    if enc is None:
        return "UNREADABLE"
    try:
        if not _header(path, enc, _sep(path, enc)):
            return "NO_HEADER"
    except (pd.errors.EmptyDataError, pd.errors.ParserError):
        return "NO_HEADER"
    return None


def profile_file(
    path: str | Path,
    prefer: list[str] | None = None,
    *,
    dataset_id: str | None = None,
    column_map: dict[str, str] | None = None,
) -> IngestFile | None:
    """파일 하나의 반입 기록. 읽을 수 없거나 어떤 데이터인지 모르면 None (unknown_files로).

    dataset_id·column_map을 주면 지문 대신 사용자가 연결한 대로 읽습니다 (match=user_mapped).
    """
    if skip_reason(path):
        return None
    enc, guessed = _encoding(path)
    sep = _sep(path, enc)
    header = _header(path, enc, sep)
    user = bool(dataset_id)
    if dataset_id:
        ds = get_spec(dataset_id)
        column_map = {k: v for k, v in (column_map or {}).items() if v}
        if {_norm(v) for v in column_map.values()} - {_norm(c) for c in header}:
            return None
        if not set(required_columns(ds)) <= set(column_map):
            return None
    else:
        ds, column_map = identify_map(header, prefer)
    if ds is None:
        return None
    dcol = _date_col(ds)
    src = _norm(column_map.get(dcol.en, dcol.en))
    raw_dates = _read(path, enc, usecols=lambda c: _norm(c) == src, column_map=column_map, sep=sep)[dcol.en]
    dates = parse_dates(raw_dates, ds.period).dropna()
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
        path=str(path), sha256=hashlib.sha256(_bytes(path)).hexdigest(), encoding=enc, sep=sep,
        dataset_id=ds.id,
        match="user_mapped" if user else "fingerprint", column_map=column_map, period_covered=covered,
        rows=len(raw_dates), grade=ds.grade, issues=issues,
    )  # fmt: skip


def expected_months(plan: PlanDraft, check: PlanCheck) -> dict[str, list[str]]:
    """계획이 센터에서 받아야 하는 (데이터 → 달 목록 YYYY-MM). 판이 나뉜 데이터는 달마다 그달을 덮는
    가장 새 판으로 나눕니다 (예: 유동인구 2025-04까지 v01, 2025-05부터 v02). oreum.spec.version_months."""
    months = check.months()  # 쓰는 구간의 달만 (제주 전체·현황은 그 사이 달을 받지 않음)
    out: dict[str, list[str]] = {}
    for d in plan.dataset_ids:
        if get_spec(d).source == "center":
            for v, ms in version_months(d, months).items():
                out.setdefault(v, []).extend(m for m in ms if m not in out.get(v, []))
    return out


def profile_paths(paths: list[str | Path], plan: PlanDraft, check: PlanCheck) -> IngestManifest:
    """파일 목록(폴더의 CSV 또는 끌어다 놓은 파일) → 반입 기록. 폴더 읽기와 업로드가 같은 길을 탑니다."""
    files, unknown, skipped = [], [], {}
    for path in paths:
        why = skip_reason(path)
        if why:
            skipped[file_name(path)] = why
            continue
        rec = profile_file(path, series_ids(plan.dataset_ids))  # 같은 계열의 다른 판 파일도 알아봄
        if rec is None:
            unknown.append(file_name(path))
        else:
            files.append(rec)
    return _manifest(files, unknown, plan, check, skipped)


def profile_csv(folder: Path, plan: PlanDraft, check: PlanCheck) -> IngestManifest:
    """폴더의 *.csv를 식별하고, 계획에 필요한 달 중 빠진 달을 찾습니다."""
    return profile_paths(sorted(Path(folder).glob("*.csv")), plan, check)


def map_unknown(
    manifest: IngestManifest,
    folder: Path | None,
    name: str,
    dataset_id: str,
    column_map: dict[str, str],
    plan: PlanDraft,
    check: PlanCheck,
) -> IngestManifest:
    """모르는 파일 하나를 사용자가 고른 데이터·칼럼으로 연결해 반입 기록에 넣습니다.
    folder가 None이면 업로드한 파일(메모리)에서 찾습니다.

    연결이 맞지 않으면(칼럼이 파일에 없음, 필수 칼럼 빠짐) IngestError.
    """
    path = upload_path(name) if folder is None else Path(folder) / name
    rec = profile_file(path, dataset_id=dataset_id, column_map=column_map)
    if rec is None:
        raise IngestError(f"{name}: 고른 칼럼으로 읽을 수 없습니다. 필수 칼럼을 모두 골라 주세요")
    unknown = [u for u in manifest.unknown_files if u != name]
    return _manifest([*manifest.files, rec], unknown, plan, check, manifest.skipped)


def upload_path(name: str) -> str:
    """업로드한 파일 이름 → 메모리 경로 (가장 나중에 올린 것)."""
    hits = [k for k in _uploads() if k.rsplit("/", 1)[-1] == name]
    if not hits:
        raise IngestError(f"{name}: 올린 파일이 지워졌습니다. 다시 올려 주세요")
    return hits[-1]


def _months_of(f: IngestFile) -> set[str]:
    return set(pd.period_range(*f.period_covered, freq="M").strftime("%Y-%m")) if f.period_covered else set()


def _mark_duplicates(files: list[IngestFile]) -> list[IngestFile]:
    """같은 데이터에서 내용이 똑같은 파일은 하나만 쓰고(DUP_FILE), 같은 달이 든 파일이 내용이 다르면
    둘 다 OVERLAP (분석 전에 막음, C4). 칼럼 연결이 다른 것은 같은 파일로 보지 않음."""
    out, seen = [], {}
    for f in files:
        key = (f.dataset_id, f.sha256)
        if key in seen:
            out.append(f.model_copy(update={"issues": [*f.issues, "DUP_FILE"]}))
            continue
        seen[key] = f
        out.append(f)
    for i, a in enumerate(out):
        if "DUP_FILE" in a.issues:
            continue
        for j in range(i + 1, len(out)):
            b = out[j]
            if "DUP_FILE" in b.issues or a.dataset_id != b.dataset_id or not (_months_of(a) & _months_of(b)):
                continue
            if _same_rows(a, b):  # 인코딩·칼럼 순서만 다르고 행은 같음 → 하나만 씀
                out[j] = b.model_copy(update={"issues": [*b.issues, "DUP_FILE"]})
                continue
            for x in (a, b):
                if "OVERLAP" not in x.issues:
                    x.issues.append("OVERLAP")
    return out


def _same_rows(a: IngestFile, b: IngestFile) -> bool:
    """두 파일의 행이 같은가 (칼럼 이름·순서·인코딩·구분자는 따지지 않음). 같은 달이 겹칠 때만 읽습니다."""
    fa = _read(a.path, a.encoding, column_map=a.column_map, sep=a.sep)
    fb = _read(b.path, b.encoding, column_map=b.column_map, sep=b.sep)
    if set(fa.columns) != set(fb.columns) or len(fa) != len(fb):
        return False
    cols = sorted(fa.columns)
    key = lambda df: df[cols].sort_values(cols).reset_index(drop=True)  # noqa: E731
    return key(fa).equals(key(fb))


def _manifest(
    files: list[IngestFile], unknown: list[str], plan: PlanDraft, check: PlanCheck,
    skipped: dict[str, str] | None = None,
) -> IngestManifest:  # fmt: skip
    files = _mark_duplicates(files)
    have: dict[str, set[str]] = {}
    for f in files:
        if "DUP_FILE" not in f.issues:
            have.setdefault(f.dataset_id, set()).update(_months_of(f))
    missing = [
        MissingItem(dataset_id=d, month=m)
        for d, months in expected_months(plan, check).items()
        for m in months
        if m not in have.get(d, set())
    ]
    return IngestManifest(files=files, missing=missing, unknown_files=unknown, skipped=skipped or {})


def is_synthetic(manifest: IngestManifest) -> bool:
    return bool(manifest.files) and all(SYNTHETIC_MARK in file_name(f.path) for f in manifest.files)


# 값 읽기 (docs/센터_CSV_시험.md B1~B6, C1·C5·C6, D1~D4).
# 말없이 빠지거나 두 번 더해지는 값이 없게 종류별로 셉니다.
MISSING_TOKENS = {"", "null", "na", "n/a", "nan", "none", "-", "--", "."}
TOTAL_TOKENS = {"합계", "소계", "총계", "전체", "계", "total", "subtotal", "sum"}
MAX_BAD_SHARE = 0.5  # 값을 못 읽은 행, 칸 수가 맞지 않는 줄이 이보다 많으면 분석하지 않음
# 같은 지역의 평소 값보다 이만큼 크면 «튀는 값»으로 알림. 평소 값은 아래쪽 4분의 1 값(OUTLIER_BASE)으로 봄:
# 중앙값으로 보면 읽은 값의 절반이 통째로 부풀었을 때(두 달을 읽었는데 한 달이 500배) 기준까지 오염돼
# 알리지 못함. 쓰는 달만 읽게 되면서 일 단위 한 달 현황이 그 경우가 됐음 (2026-11-16)
OUTLIER_TIMES = 20
OUTLIER_BASE = 0.25


def _is_masked(v: str) -> bool:
    v = v.replace(" ", "")
    return bool(v) and (v.startswith("<") or "미만" in v or set(v) <= {"*"} or v.lower() in ("x", "masked"))


def read_numbers(values: pd.Series) -> tuple[pd.Series, dict[str, int]]:
    """문자열 칸 → 숫자. 쉼표·공백은 떼고 읽고, 못 읽은 행은 종류별로 셉니다 (결측·가림·글자·음수)."""
    s = values.fillna("").astype(str).str.strip()
    clean = s.str.replace(",", "", regex=False).str.replace(" ", "", regex=False)
    num = pd.to_numeric(clean, errors="coerce")
    bad = num.isna()
    missing = bad & s.str.lower().isin(MISSING_TOKENS)
    masked = bad & ~missing & s.map(_is_masked)
    text = bad & ~missing & ~masked
    stats = {
        "missing": int(missing.sum()),
        "masked": int(masked.sum()),
        "text": int(text.sum()),
        "negative": int((num < 0).sum()),
    }
    return num, stats


def parse_dates(values: pd.Series, period: str) -> pd.Series:
    """«202401»·«2024-01»·«2024.01»·«20240115»·«2024-01-15»를 숫자만 보고 읽습니다 (C1).
    월 단위 데이터에 일까지 적혀 있으면 그달 1일로 봅니다. 못 읽으면 NaT."""
    digits = values.fillna("").astype(str).str.replace(r"\D", "", regex=True)
    out = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    six, eight = digits.str.len() == 6, digits.str.len() == 8
    out[six] = pd.to_datetime(digits[six], format="%Y%m", errors="coerce")
    out[eight] = pd.to_datetime(digits[eight], format="%Y%m%d", errors="coerce")
    if period == "M":
        out = out.dt.to_period("M").dt.start_time
    return out


def _emd_code(v: str, codes: set[str], names: dict[str, str]) -> str | None:
    """행정동 칸 값 → 코드 (D2·D3).
    코드 8자리·10자리(«5011025000»), 이름(«애월읍», «제주시 애월읍»)을 모두 받습니다."""
    v = str(v).strip()
    compact = v.replace(" ", "")
    if compact.isdigit():
        return compact[:8] if compact[:8] in codes else None
    for token in reversed(v.split()):
        if token in names:
            return names[token]
    return None


def _bjd_emd(df: pd.DataFrame, ds: SpecDataset) -> tuple[pd.Series, int]:
    """법정동 행 → 행정동 코드. 시 칼럼이 없으면 이름이 한 곳뿐인 법정동만 연결하고,
    두 시에 다 있는 이름(«월평동»)은 시를 알 수 없어 뺍니다 (D4). (코드, 시를 몰라 뺀 행 수)."""
    name_col = next((c for c in BJD_NAME_COLS if c in df.columns), None)
    if name_col is None:
        raise IngestError(f"{ds.name_ko}에서 법정동 이름 칼럼을 찾지 못했습니다")
    city_col = next((c for c in (*CITY_COLS, "dstrct_se") if c in df.columns), None)
    b = refs.bjd_to_emd()
    by_pair = b.set_index(["city", "bjd_nm"])["emd_nm"].to_dict()
    once = b.groupby("bjd_nm")["city"].transform("nunique") == 1
    unique = b[once].set_index("bjd_nm")["emd_nm"].to_dict()
    known = set(b["bjd_nm"])
    names = refs.emd().set_index("emd_nm")["emd_cd"].to_dict()
    bjd = df[name_col].fillna("").astype(str).str.strip()
    city = df[city_col].fillna("").astype(str).str.strip() if city_col else pd.Series("", index=df.index)
    out, ambiguous = [], 0
    for c, n in zip(city, bjd, strict=True):
        emd = by_pair.get((c, n)) or unique.get(n)
        if emd is None and n in known:
            ambiguous += 1
        out.append(names.get(emd) if emd else None)
    return pd.Series(out, index=df.index, dtype=object), ambiguous


def _drop_totals(df: pd.DataFrame, cols: list[str]) -> tuple[pd.DataFrame, int]:
    """«합계»·«소계»·«전체» 행을 뺍니다 (C6). 그 칸에 합계 행밖에 없으면(늘 «전체»인 칸) 그대로 둡니다."""
    dropped = 0
    for c in cols:
        if c not in df.columns:
            continue
        total = df[c].fillna("").astype(str).str.strip().str.lower().isin(TOTAL_TOKENS)
        if total.any() and not total.all():
            dropped += int(total.sum())
            df = df[~total]
    return df, dropped


def center_panel(
    manifest: IngestManifest, dataset_id: str, metric_id: str, filters: list[DimFilter] | None = None
) -> tuple[pd.DataFrame, int]:
    """반입한 파일 → 행정동·기간 합계 표준 패널. 돌려주는 두 번째 값은 행정동을 찾지 못한 행 수.

    법정동 데이터는 (시, 법정동 이름) → 행정동으로 합칩니다 (bjd_to_emd.csv).
    filters가 있으면 그 칸에 검색어가 든 행만 남기고, 업종 같은 다른 칼럼은 모두 더합니다.
    맞는 행이 하나도 없으면 IngestError (행 값은 문구에 넣지 않음).
    읽으며 고치거나 뺀 행 수는 panel.attrs["read"]에 종류별로 남깁니다 (docs/센터_CSV_시험.md).
    """
    ds = get_spec(dataset_id)
    value_col = metric_column(ds, metric_id)
    col = next(c for c in ds.columns if c.en == value_col)
    count_col = col.count_pair if col.role == "amount" else (value_col if col.role == "count" else None)
    dcol = _date_col(ds)
    files = [f for f in manifest.files if f.dataset_id == dataset_id and "DUP_FILE" not in f.issues]
    if any("OVERLAP" in f.issues for f in files):
        raise IngestError(f"{ds.name_ko}: 같은 달이 든 파일이 둘 있는데 내용이 다릅니다. 하나만 남겨 주세요")
    frames = [_read(f.path, f.encoding, column_map=f.column_map, sep=f.sep) for f in files]
    if not frames:
        raise IngestError(f"{ds.name_ko} 파일이 없습니다")
    bad_lines = sum(f.attrs.get("bad_lines", 0) for f in frames)  # 합치면 attrs가 사라지므로 먼저 셈
    df = pd.concat(frames, ignore_index=True)
    # 깨진 줄이 읽은 줄보다 많으면(전체의 절반 초과) 남은 줄로 판정하지 않음: 파일이 잘못 저장됐을 가능성이 큼
    if bad_lines and bad_lines / (bad_lines + len(df)) > MAX_BAD_SHARE:
        raise IngestError(
            f"{ds.name_ko}: 칸 수가 맞지 않는 줄이 절반이 넘어 분석할 수 없습니다 "
            f"({bad_lines + len(df):,}줄 가운데 {bad_lines:,}줄). 파일이 잘못 저장됐을 수 있으니 "
            "조회 시스템에서 다시 받아 주세요"
        )
    read: dict[str, int] = {"rows": len(df), "bad_lines": bad_lines}
    before = len(df)
    df = df.drop_duplicates()
    read["duplicates"] = before - len(df)
    df, read["totals"] = _drop_totals(
        df, [c.en for c in ds.columns if c.role in ("region", "region_attr", "dim")]
    )
    for f in filters or []:
        if f.column not in df.columns:
            raise IngestError(f"{ds.name_ko} 파일에 조건으로 고른 칸({f.column})이 없습니다")
        df = df[df[f.column].fillna("").str.contains(f.contains.strip(), regex=False)]
        if df.empty:
            ko = next((c.ko for c in ds.columns if c.en == f.column), f.column)
            raise IngestError(f"{ko}에 «{f.contains}» 글자가 든 행이 없습니다. 포함할 말을 바꿔 주세요")

    emd = refs.emd()
    if ds.region_level == "emd":
        rcol = next(c.en for c in ds.columns if c.role == "region")
        codes, names = set(emd["emd_cd"]), dict(zip(emd["emd_nm"], emd["emd_cd"], strict=True))
        df = df.assign(emd_cd=[_emd_code(v, codes, names) for v in df[rcol].fillna("")])
        read["ambiguous"] = 0
    elif ds.region_level == "bjd":
        codes_s, read["ambiguous"] = _bjd_emd(df, ds)
        df = df.assign(emd_cd=codes_s)
    else:
        unit = msg.REGION_LEVEL_KO.get(ds.region_level, ds.region_level)
        raise IngestError(f"{ds.name_ko}는 읍면동으로 합칠 수 없는 단위({unit})입니다")
    unmapped = int(df["emd_cd"].isna().sum()) - read["ambiguous"]
    if len(df) and df["emd_cd"].isna().all():
        raise IngestError(
            f"{ds.name_ko}의 지역 칸을 행정동으로 연결하지 못했습니다. 지역 칼럼을 확인해 주세요"
        )
    df = df.dropna(subset=["emd_cd"])
    dates = parse_dates(df[dcol.en], ds.period)
    read["bad_dates"] = int(dates.isna().sum())
    df = df.assign(date=dates.dt.date)[dates.notna()]
    value, vstats = read_numbers(df[value_col])
    read.update(vstats)
    bad = vstats["missing"] + vstats["masked"] + vstats["text"]
    if len(df) and bad / len(df) > MAX_BAD_SHARE:
        raise IngestError(f"{ds.name_ko}: {col.ko} 값이 비었거나 가려진 행이 절반이 넘어 분석할 수 없습니다")
    df = df.assign(value=value, count=read_numbers(df[count_col])[0] if count_col else float("nan"))
    df = df[df["value"].notna()]
    # 판매단가(1-24)는 더하면 뜻이 없어 평균으로
    how = "mean" if value_col == "unit_price" else "sum"
    g = df.groupby(["date", "emd_cd"], as_index=False).agg(
        value=("value", how), count=("count", lambda s: s.sum() if s.notna().any() else None)
    )
    usual = g.groupby("emd_cd")["value"].transform(lambda s: s.quantile(OUTLIER_BASE))
    read["outliers"] = int(((usual > 0) & (g["value"] > usual * OUTLIER_TIMES)).sum())
    names_by_cd = emd.set_index("emd_cd")["emd_nm"]
    panel = g.assign(
        period=ds.period, emd_nm=g["emd_cd"].map(names_by_cd), metric_id=metric_id, source_id=ds.id,
        grade=ds.grade, synthetic=bool(is_synthetic(manifest)),
    )  # fmt: skip
    panel = panel[PANEL_COLUMNS].sort_values(["date", "emd_cd"]).reset_index(drop=True)
    panel.attrs["read"] = read
    return panel, unmapped


def read_notes(read: dict[str, int], unmapped: int, metric_ko: str) -> list[str]:
    """읽으며 고치거나 뺀 행을 화면·보고서 «분석 한계»에 적을 문장으로 (행 값은 넣지 않음)."""
    out = []
    if read.get("duplicates"):
        out.append(f"똑같은 행 {read['duplicates']:,}개는 한 번만 셌습니다")
    if read.get("totals"):
        out.append(f"«합계»·«소계» 같은 합계 행 {read['totals']:,}개는 두 번 더해지지 않게 뺐습니다")
    if unmapped:
        out.append(f"행정동을 찾지 못한 행 {unmapped:,}개는 뺐습니다")
    if read.get("ambiguous"):
        out.append(
            "시가 적혀 있지 않아 어느 동인지 알 수 없는 법정동(월평동 등) "
            f"행 {read['ambiguous']:,}개는 뺐습니다"
        )
    if read.get("bad_dates"):
        out.append(f"날짜를 읽지 못한 행 {read['bad_dates']:,}개는 뺐습니다")
    if read.get("bad_lines"):
        out.append(f"칸 수가 맞지 않는 줄 {read['bad_lines']:,}개는 읽지 못해 뺐습니다")
    for key, what in (
        ("missing", "비어 있는"),
        ("masked", "가림 표시(«*»·«10 미만» 등)인"),
        ("text", "숫자가 아닌"),
    ):
        if read.get(key):
            out.append(f"{metric_ko} 값이 {what} 행 {read[key]:,}개는 빼고 셌습니다")
    if read.get("negative"):
        out.append(
            f"{metric_ko} 값이 음수인 행이 {read['negative']:,}개 있습니다 "
            "(환불 등일 수 있어 그대로 셌습니다)"
        )
    if read.get("outliers"):
        out.append(
            f"같은 지역의 다른 기간보다 {OUTLIER_TIMES}배 넘게 큰 값이 {read['outliers']:,}곳 있습니다. "
            "원본 파일을 확인해 보세요 (판정에는 그대로 썼습니다)"
        )
    return out


def months_text(items: list[MissingItem]) -> list[str]:
    """빠진 달 → «2026년 3월» 같은 화면 문구."""
    return [f"{int(i.month[:4])}년 {int(i.month[5:])}월" for i in items]


def covered_range(manifest: IngestManifest) -> tuple[date, date] | None:
    spans = [f.period_covered for f in manifest.files if f.period_covered]
    if not spans:
        return None
    return min(a for a, _ in spans), max(b for _, b in spans)
