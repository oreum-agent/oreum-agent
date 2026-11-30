"""AI·허브 키를 담당자 암호로 잠가 두는 파일 (keys.lock).

.env에 키를 글자 그대로 두면 같은 PC를 쓰는 사람이 파일을 열어 가져갈 수 있습니다 (2026-11-16 사용자 지적).
- 키는 담당자 암호에서 만든 열쇠(scrypt)로 암호화해 keys.lock에 둡니다 (Fernet: AES-CBC + HMAC).
  암호와 풀린 키는 디스크에 쓰지 않습니다.
- 오름을 켜면 잠겨 있고, 담당자가 암호를 넣으면 이 프로세스의 메모리에만 풀립니다.
  이용자가 바뀌어도 서버가 켜져 있는 동안은 풀린 채로 있습니다.
- 암호를 잊으면 되살릴 방법이 없습니다. keys.lock을 지우고 키를 다시 넣습니다.

막지 못하는 것: 같은 Windows 계정에서 오름 코드를 고쳐 두거나 실행 중인 프로세스의 메모리를 읽는 것.
그것까지 막으려면 담당자와 이용자의 Windows 계정을 나눠야 합니다 (사용설명서).

이 모듈은 경로를 받아서만 일합니다. 어느 키가 여기 들어가는지는 oreum.config가 정합니다.
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

VERSION = 1
MIN_PASSWORD = 8
SCRYPT = {"n": 2**15, "r": 8, "p": 1}  # 암호 한 번 맞춰 보는 데 약 0.1초 (마구 넣어 보기를 느리게)

MAX_TRIES = 5  # 이만큼 잇달아 틀리면 WAIT_SEC초 동안 받지 않음 (화면에서 마구 넣어 보기를 막음)
WAIT_SEC = 30
_fails: dict[Path, tuple[int, float]] = {}  # 파일 경로 → (잇달아 틀린 횟수, 다시 받을 수 있는 시각)

# 풀린 상태: 파일 경로 → (열쇠, 키 이름 → 값). 프로세스 메모리에만 있음
_open: dict[Path, tuple[bytes, dict[str, str]]] = {}


class KeyLockError(Exception):
    """잠금 파일을 다룰 수 없음 (문구는 화면에 그대로 보여도 됨, 키·암호는 들어가지 않음)."""


class Locked(KeyLockError):
    """잠겨 있어 읽거나 바꿀 수 없음."""


class WrongPassword(KeyLockError):
    """암호가 틀림."""


class WeakPassword(KeyLockError):
    """암호가 너무 짧음."""


class TooManyTries(KeyLockError):
    """암호를 잇달아 틀려 잠깐 받지 않음. seconds초 뒤에 다시."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"암호를 여러 번 틀렸습니다. {seconds}초 뒤에 다시 해 주세요")
        self.seconds = seconds


def _key(password: str, salt: bytes, params: dict) -> bytes:
    kdf = Scrypt(salt=salt, length=32, n=params["n"], r=params["r"], p=params["p"])
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["v"] != VERSION or not {"salt", "token", "scrypt", "names"} <= set(data):
            raise ValueError
        return data
    except (OSError, ValueError, KeyError, TypeError):
        raise KeyLockError("키 잠금 파일을 읽을 수 없습니다 (파일이 깨졌거나 다른 판입니다)") from None


def _save(path: Path, key: bytes, salt: bytes, params: dict, values: dict[str, str]) -> None:
    token = Fernet(key).encrypt(json.dumps(values, ensure_ascii=False).encode("utf-8"))
    data = {
        "v": VERSION,
        "scrypt": params,
        "salt": base64.b64encode(salt).decode("ascii"),
        # 잠겨 있어도 «어느 키가 저장돼 있는지»는 화면이 알아야 함. 이름뿐이라 비밀이 아님
        "names": sorted(values),
        "token": token.decode("ascii"),
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)  # 쓰다가 끊겨도 반쯤 쓴 파일이 남지 않게


def exists(path: Path) -> bool:
    return path.exists()


def is_open(path: Path) -> bool:
    """이 프로세스에서 풀려 있는가. 파일이 사라졌으면 풀린 상태도 버립니다."""
    if path in _open and not path.exists():
        _open.pop(path)
    return path in _open


def names(path: Path) -> list[str]:
    """저장된 키 이름 (잠겨 있어도 알 수 있음). 파일이 없으면 빈 목록."""
    if not path.exists():
        return []
    return list(_open[path][1]) if is_open(path) else list(_load(path)["names"])


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise WeakPassword(f"암호는 {MIN_PASSWORD}자 이상이어야 합니다")


def create(path: Path, password: str, values: dict[str, str]) -> None:
    """새 암호로 잠금 파일을 만들고 풀린 상태로 둡니다. 이미 있으면 만들지 않습니다 (덮어쓰면 키를 잃음)."""
    if path.exists():
        raise KeyLockError("이미 키 잠금 파일이 있습니다")
    check_password(password)
    salt = os.urandom(16)
    key = _key(password, salt, SCRYPT)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save(path, key, salt, SCRYPT, dict(values))
    _open[path] = (key, dict(values))


def unlock(path: Path, password: str) -> None:
    """암호가 맞으면 이 프로세스에서 풉니다. 틀리면 WrongPassword."""
    data = _load(path)
    count, until = _fails.get(path, (0, 0.0))
    if (left := until - time.monotonic()) > 0:
        raise TooManyTries(int(left) + 1)
    key = _key(password, base64.b64decode(data["salt"]), data["scrypt"])
    try:
        values = json.loads(Fernet(key).decrypt(data["token"].encode("ascii")))
    except InvalidToken:
        count += 1
        _fails[path] = (0, time.monotonic() + WAIT_SEC) if count >= MAX_TRIES else (count, 0.0)
        raise WrongPassword("암호가 맞지 않습니다") from None
    _fails.pop(path, None)
    _open[path] = (key, values)


def lock(path: Path) -> None:
    """풀린 상태를 버립니다 (파일은 그대로)."""
    _open.pop(path, None)


def get(path: Path, name: str) -> str | None:
    """풀려 있으면 그 키의 값. 잠겨 있거나 없으면 None."""
    return _open[path][1].get(name) if is_open(path) else None


def put(path: Path, name: str, value: str) -> None:
    """키 하나를 넣거나 바꿉니다. 빈 값이면 지웁니다. 잠겨 있으면 Locked."""
    if not is_open(path):
        raise Locked("키가 잠겨 있습니다. 담당자 암호로 먼저 풀어 주세요")
    key, values = _open[path]
    values = {**values, name: value.strip()}
    if not value.strip():
        values.pop(name)
    data = _load(path)
    _save(path, key, base64.b64decode(data["salt"]), data["scrypt"], values)
    _open[path] = (key, values)


def change_password(path: Path, old: str, new: str) -> None:
    """암호를 바꿉니다. 지금 암호가 맞아야 합니다 (풀려 있어도 다시 확인)."""
    check_password(new)
    unlock(path, old)
    rekey(path, new)


def rekey(path: Path, new: str) -> None:
    """풀려 있는 키를 새 암호로 다시 잠급니다. 지금 암호를 확인한 바로 뒤에만 부릅니다."""
    check_password(new)
    if not is_open(path):
        raise Locked("키가 잠겨 있습니다. 담당자 암호로 먼저 풀어 주세요")
    _, values = _open[path]
    salt = os.urandom(16)
    key = _key(new, salt, SCRYPT)
    _save(path, key, salt, SCRYPT, values)
    _open[path] = (key, values)


def destroy(path: Path) -> None:
    """잠금 파일을 지웁니다 (키를 모두 지울 때). 풀려 있어야 합니다.

    암호를 잊었을 때는 오름이 지워 주지 않습니다: 담당자가 keys.lock 파일을 직접 지웁니다.
    화면에서 암호 없이 지울 수 있으면 이용자가 담당자의 키를 날릴 수 있습니다.
    """
    if path.exists() and not is_open(path):
        raise Locked("키가 잠겨 있습니다. 담당자 암호로 먼저 풀어 주세요")
    _open.pop(path, None)
    path.unlink(missing_ok=True)
