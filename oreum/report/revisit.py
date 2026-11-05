"""재방문 코드 — 다시 실행하는 데 필요한 설정만 짧은 코드에 담습니다 (스키마 설계 12장, docs/idea.md 6장).

Crockford Base32, 끝 10비트는 CRC-10(오타 검출). 데이터 값이나 값에서 계산한 해시는 넣지 않으므로
반출 점검 대상이지만 항상 통과합니다. 화면에는 4자씩 묶어 보여 줍니다.

형식 2 (2026-11-05, 센터 PC에서 손으로 옮겨 적기 쉽게): 필요한 만큼만 담아 길이가 16·20·24·28자.
지역 1~2곳이면 16자. 순서대로:

| 필드 | 비트 | 내용 |
| --- | --- | --- |
| version | 3 | 2 |
| kind | 3 | status/single/multi/staggered/islandwide |
| dataset | 7 | spec_dict 순번 |
| metric | 4 | 그 데이터의 지표 순번 |
| n_targets | 3 | 대상 지역 수 (0~4) |
| targets | n × 6 | 행정동 번호(0~42) |
| start | 14 | 2015-01-01부터 일수 |
| length | 8 | 사건 길이(일) 또는 개월 수 |
| stagger | (n−1) × 8 | 시차 시행일 때만: 대상 2~4의 시작일 차이(일) |
| flags | 6 | 방향(2) · 강수(1) · 묶음 B(1) · 영리(1) · 전년 대비(1) |
| rules_version | 4 | 규칙 파일 버전 |
| custom_seed | 1 (+32) | 기본 시드가 아니면 1 뒤에 32비트 시드 |
| (빈 비트) | 나머지 | 0 |
| crc | 10 | CRC-10 |

형식 1(32자, 시드·빈 칸까지 고정 자리)은 읽기만 합니다 (이미 적어 둔 코드).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from oreum.data import refs
from oreum.schema.common import MAX_TARGETS, Bundle, Direction, Kind
from oreum.spec import load_spec

VERSION = 1  # 형식 1 (32자, 읽기만)
VERSION2 = 2
LENGTHS = (16, 20, 24, 28)  # 형식 2 코드 길이 (4자 묶음)
DEFAULT_SEED = 20261120  # rules.yaml seed (바뀌면 custom_seed로 담김)
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford Base32 (I·L·O·U 없음)
EPOCH = date(2015, 1, 1)
EMPTY = 63
KINDS: tuple[Kind, ...] = ("status", "single", "multi", "staggered", "islandwide")
DIRECTIONS: tuple[Direction, ...] = ("two", "up", "down")
CRC_POLY = 0x233  # CRC-10 (x^10 + x^9 + x^5 + x^4 + x + 1)
FIELDS = [  # (이름, 비트) — 앞에서부터 순서대로
    ("version", 4), ("kind", 3), ("dataset", 10), ("metric", 6),
    ("t0", 6), ("t1", 6), ("t2", 6), ("t3", 6),
    ("start", 14), ("length", 8), ("s1", 8), ("s2", 8), ("s3", 8),
    ("direction", 2), ("rain", 1), ("bundle_b", 1), ("commercial", 1), ("yoy", 1),
    ("rules_version", 8), ("seed", 32), ("reserved", 11),
]  # fmt: skip
PAYLOAD_BITS = sum(b for _, b in FIELDS)  # 150
assert PAYLOAD_BITS + 10 == 160


class RevisitCodeError(ValueError):
    """잘못 적은 코드 (글자 수·글자·체크섬). 화면은 message를 그대로 보여 줍니다."""


@dataclass(frozen=True)
class RevisitPlan:
    """코드로 복원되는 계획. 질문 문장은 담지 않습니다 (복원하면 계획 화면에 필드만 채움)."""

    kind: Kind
    dataset_id: str
    metric_id: str
    targets: tuple[str, ...]  # 행정동 코드, 최대 4곳
    start: date
    length: int  # 일 단위는 일수, 월 단위는 개월 수
    rules_version: int
    seed: int
    stagger_days: tuple[int, ...] = ()  # 시차 시행: 대상 2~4의 시작일 − 대상 1의 시작일
    direction: Direction = "two"
    rain: bool = False
    bundle: Bundle = "A"  # R등급 반출 묶음 (O등급만인 실행도 A로 둠)
    commercial: bool = False
    yoy: bool = False


def _crc10(bits: int, n_bits: int) -> int:
    crc = 0
    for i in range(n_bits - 1, -1, -1):
        top = ((crc >> 9) & 1) ^ ((bits >> i) & 1)
        crc = (crc << 1) & 0x3FF
        if top:
            crc ^= CRC_POLY & 0x3FF
    return crc


def _put(value: int, bits: int, name: str) -> int:
    if not 0 <= value < (1 << bits):
        raise ValueError(f"재방문 코드의 {name} 값({value})이 {bits}비트 범위를 넘습니다")
    return value


def _encode_v1(plan: RevisitPlan) -> str:
    """형식 1 (32자). 시험에서 예전 코드를 만들 때만 씁니다."""
    specs = load_spec()
    ids = [d.id for d in specs]
    ds = specs[ids.index(plan.dataset_id)]
    emd_idx = dict(zip(refs.emd()["emd_cd"], refs.emd()["idx"].astype(int), strict=True))
    if len(plan.targets) > MAX_TARGETS:
        raise ValueError(f"대상 지역은 최대 {MAX_TARGETS}곳입니다")
    t = [emd_idx[c] for c in plan.targets] + [EMPTY] * (MAX_TARGETS - len(plan.targets))
    s = list(plan.stagger_days) + [0] * (3 - len(plan.stagger_days))
    values = {
        "version": VERSION, "kind": KINDS.index(plan.kind), "dataset": ids.index(plan.dataset_id),
        "metric": ds.metrics.index(plan.metric_id), "t0": t[0], "t1": t[1], "t2": t[2], "t3": t[3],
        "start": (plan.start - EPOCH).days, "length": plan.length, "s1": s[0], "s2": s[1], "s3": s[2],
        "direction": DIRECTIONS.index(plan.direction), "rain": int(plan.rain),
        "bundle_b": int(plan.bundle == "B"), "commercial": int(plan.commercial), "yoy": int(plan.yoy),
        "rules_version": plan.rules_version, "seed": plan.seed, "reserved": 0,
    }  # fmt: skip
    payload = 0
    for name, bits in FIELDS:
        payload = (payload << bits) | _put(values[name], bits, name)
    whole = (payload << 10) | _crc10(payload, PAYLOAD_BITS)
    return "".join(ALPHABET[(whole >> (5 * i)) & 31] for i in range(31, -1, -1))


def encode(plan: RevisitPlan) -> str:
    """계획 → 형식 2 코드 (구분자 없이, 16~28자). 화면 표시는 format_code."""
    specs = load_spec()
    ids = [d.id for d in specs]
    ds = specs[ids.index(plan.dataset_id)]
    emd_idx = dict(zip(refs.emd()["emd_cd"], refs.emd()["idx"].astype(int), strict=True))
    if len(plan.targets) > MAX_TARGETS:
        raise ValueError(f"대상 지역은 최대 {MAX_TARGETS}곳입니다")
    parts: list[tuple[int, int, str]] = [
        (VERSION2, 3, "version"), (KINDS.index(plan.kind), 3, "kind"),
        (ids.index(plan.dataset_id), 7, "dataset"),
        (ds.metrics.index(plan.metric_id), 4, "metric"), (len(plan.targets), 3, "n_targets"),
        *[(emd_idx[c], 6, "target") for c in plan.targets],
        ((plan.start - EPOCH).days, 14, "start"), (plan.length, 8, "length"),
    ]  # fmt: skip
    if plan.kind == "staggered":
        days = list(plan.stagger_days) + [0] * (len(plan.targets) - 1 - len(plan.stagger_days))
        parts += [(d, 8, "stagger") for d in days]
    parts += [
        (DIRECTIONS.index(plan.direction), 2, "direction"), (int(plan.rain), 1, "rain"),
        (int(plan.bundle == "B"), 1, "bundle"), (int(plan.commercial), 1, "commercial"),
        (int(plan.yoy), 1, "yoy"),
        (plan.rules_version, 4, "rules_version"), (int(plan.seed != DEFAULT_SEED), 1, "custom_seed"),
    ]  # fmt: skip
    if plan.seed != DEFAULT_SEED:
        parts.append((plan.seed, 32, "seed"))
    used = sum(b for _, b, _ in parts)
    n_chars = next(n for n in LENGTHS if used + 10 <= 5 * n)
    payload_bits = 5 * n_chars - 10
    payload = 0
    for value, bits, name in parts:
        payload = (payload << bits) | _put(value, bits, name)
    payload <<= payload_bits - used  # 남는 비트는 0
    whole = (payload << 10) | _crc10(payload, payload_bits)
    return "".join(ALPHABET[(whole >> (5 * i)) & 31] for i in range(n_chars - 1, -1, -1))


def format_code(code: str) -> str:
    """4자씩 묶음 («7K2M-Q9XD-…»)."""
    return "-".join(code[i : i + 4] for i in range(0, len(code), 4))


def _normalize(text: str) -> str:
    s = text.upper().replace("-", "").replace(" ", "")
    return s.translate(str.maketrans({"I": "1", "L": "1", "O": "0"}))


def decode(text: str) -> RevisitPlan:
    """코드 → 계획. 구분자·소문자·헷갈리는 글자(I·L→1, O→0)는 받아 줍니다."""
    s = _normalize(text)
    if len(s) not in (*LENGTHS, 32):
        raise RevisitCodeError(f"재방문 코드는 16자입니다 (지역이 많으면 20·24자, 입력 {len(s)}자)")
    bad = [c for c in s if c not in ALPHABET]
    if bad:
        raise RevisitCodeError(f"재방문 코드에 쓸 수 없는 글자가 있습니다: {''.join(sorted(set(bad)))}")
    whole = 0
    for c in s:
        whole = (whole << 5) | ALPHABET.index(c)
    payload_bits = 5 * len(s) - 10
    payload, crc = whole >> 10, whole & 0x3FF
    if _crc10(payload, payload_bits) != crc:
        raise RevisitCodeError("재방문 코드가 맞지 않습니다. 잘못 적은 글자가 있는지 확인해 주세요")
    if len(s) != 32:
        return _decode_v2(payload, payload_bits)
    values = {}
    shift = PAYLOAD_BITS
    for name, bits in FIELDS:
        shift -= bits
        values[name] = (payload >> shift) & ((1 << bits) - 1)
    if values["version"] != VERSION:
        raise RevisitCodeError(f"이 앱이 모르는 코드 형식입니다 (버전 {values['version']})")
    specs = load_spec()
    try:
        ds = specs[values["dataset"]]
        metric = ds.metrics[values["metric"]]
        kind = KINDS[values["kind"]]
        direction = DIRECTIONS[values["direction"]]
    except IndexError as e:
        raise RevisitCodeError("재방문 코드가 이 앱의 데이터 목록과 맞지 않습니다") from e
    code_by_idx = dict(zip(refs.emd()["idx"].astype(int), refs.emd()["emd_cd"], strict=True))
    targets = tuple(code_by_idx[values[f"t{i}"]] for i in range(MAX_TARGETS) if values[f"t{i}"] != EMPTY)
    n_stagger = max(0, len(targets) - 1) if kind == "staggered" else 0
    return RevisitPlan(
        kind=kind, dataset_id=ds.id, metric_id=metric, targets=targets,
        start=EPOCH + timedelta(days=values["start"]), length=values["length"],
        rules_version=values["rules_version"], seed=values["seed"],
        stagger_days=tuple(values[f"s{i}"] for i in range(1, 1 + n_stagger)),
        direction=direction, rain=bool(values["rain"]), bundle="B" if values["bundle_b"] else "A",
        commercial=bool(values["commercial"]), yoy=bool(values["yoy"]),
    )  # fmt: skip


def _decode_v2(payload: int, payload_bits: int) -> RevisitPlan:
    pos = payload_bits

    def take(bits: int) -> int:
        nonlocal pos
        pos -= bits
        if pos < 0:
            raise RevisitCodeError("재방문 코드가 맞지 않습니다. 잘못 적은 글자가 있는지 확인해 주세요")
        return (payload >> pos) & ((1 << bits) - 1)

    if (version := take(3)) != VERSION2:
        raise RevisitCodeError(f"이 앱이 모르는 코드 형식입니다 (버전 {version})")
    specs = load_spec()
    code_by_idx = dict(zip(refs.emd()["idx"].astype(int), refs.emd()["emd_cd"], strict=True))
    try:
        kind = KINDS[take(3)]
        ds = specs[take(7)]
        metric = ds.metrics[take(4)]
        n = take(3)
        targets = tuple(code_by_idx[take(6)] for _ in range(n))
        start, length = EPOCH + timedelta(days=take(14)), take(8)
        stagger = tuple(take(8) for _ in range(n - 1)) if kind == "staggered" else ()
        direction = DIRECTIONS[take(2)]
    except (IndexError, KeyError) as e:
        raise RevisitCodeError("재방문 코드가 이 앱의 데이터 목록과 맞지 않습니다") from e
    rain, bundle_b, commercial, yoy = (bool(take(1)) for _ in range(4))
    rules_version = take(4)
    seed = take(32) if take(1) else DEFAULT_SEED
    return RevisitPlan(
        kind=kind, dataset_id=ds.id, metric_id=metric, targets=targets, start=start, length=length,
        rules_version=rules_version, seed=seed, stagger_days=stagger, direction=direction, rain=rain,
        bundle="B" if bundle_b else "A", commercial=commercial, yoy=yoy,
    )  # fmt: skip
