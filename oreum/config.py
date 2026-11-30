"""경로와 .env 읽기.

키 값은 이 모듈 밖으로 그대로 내보내지 않고, 화면·로그에는 mask_key()로 앞 4자리만 씁니다.
AI·허브 키(SECRET_NAMES)는 담당자가 암호로 잠그면 .env가 아니라 keys.lock에 암호화되어 있습니다
(oreum.keylock). 잠금 파일이 없으면 전처럼 .env에서 읽습니다 (개발 PC, 잠그기 전의 패키지).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from oreum import keylock

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "rules.yaml"
SPEC_DICT_PATH = ROOT / "spec_dict.json"
DATA_DIR = ROOT / "data"
HUB_BUNDLE_DIR = DATA_DIR / "hub"
REF_DIR = DATA_DIR / "ref"
SYNTHETIC_DIR = DATA_DIR / "synthetic"
CACHE_DIR = DATA_DIR / "cache"
RUNS_DIR = ROOT / "runs"
PROMPTS_DIR = ROOT / "oreum" / "llm" / "prompts"
ENV_PATH = ROOT / ".env"

KEY_NAMES = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "JEJU_HUB_KEY",
    "JEJU_HUB_QUOTA_POP",
    "JEJU_HUB_QUOTA_BUS",
)
# 허브 하루 호출 한도는 키마다 달라(증량 승인 여부) PC마다 .env에 둠 (oreum.data.hub.daily_quota)
SECRET_NAMES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "JEJU_HUB_KEY")  # 이 가운데 비밀인 것 («키 지우기»)


def _env_path(env_path: Path | None) -> Path:
    """부를 때 ENV_PATH를 읽습니다.

    함수 기본값으로 묶으면 시험이 경로를 바꿀 수 없어, 이 PC의 실제 .env(AI 키)에 따라 화면 시험 16개가
    건너뛰어졌음 (2026-11-11 설계 점검). 허브 캐시(hub._dir)·결과 폴더(pipeline._runs)와 같은 꼴.
    """
    return env_path or ENV_PATH


LOCK_NAME = "keys.lock"
LockState = Literal["none", "locked", "open", "broken"]


def lock_path(env_path: Path | None = None) -> Path:
    """키 잠금 파일의 자리 (.env와 같은 폴더)."""
    return _env_path(env_path).with_name(LOCK_NAME)


def lock_state(env_path: Path | None = None) -> LockState:
    """none: 잠금 파일 없음, locked: 잠김, open: 이 프로세스에서 풀림, broken: 파일을 읽을 수 없음."""
    path = lock_path(env_path)
    if not keylock.exists(path):
        return "none"
    try:
        keylock.names(path)
    except keylock.KeyLockError:
        return "broken"
    return "open" if keylock.is_open(path) else "locked"


def _locked_names(env_path: Path | None) -> list[str]:
    """잠금 파일에 든 키 이름. 파일이 없거나 읽을 수 없으면 빈 목록."""
    try:
        return keylock.names(lock_path(env_path))
    except keylock.KeyLockError:
        return []


def start_lock(password: str, env_path: Path | None = None) -> int:
    """담당자 암호로 키 잠금을 시작합니다. .env에 글자 그대로 있던 키는 잠금 파일로 옮기고 .env에서 지웁니다.

    옮긴 키의 개수를 돌려줍니다. 그 뒤 write_env는 키를 잠금 파일에만 씁니다.
    """
    plain = {n: v for n in _plain_keys(env_path) if (v := _read_plain(n, env_path))}
    keylock.create(lock_path(env_path), password, plain)
    for name in plain:
        _write_plain(name, "", env_path)
    return len(plain)


def unlock_keys(password: str, env_path: Path | None = None) -> None:
    """암호가 맞으면 이 프로세스에서 키를 풉니다 (틀리면 keylock.WrongPassword)."""
    keylock.unlock(lock_path(env_path), password)


def relock_keys(env_path: Path | None = None) -> None:
    keylock.lock(lock_path(env_path))


def change_lock_password(old: str, new: str, env_path: Path | None = None) -> None:
    keylock.change_password(lock_path(env_path), old, new)


def read_env(name: str, env_path: Path | None = None) -> str | None:
    """값을 읽습니다. 잠금 파일에 든 키는 풀려 있을 때만. 그 밖에는 .env, 없으면 환경 변수, 없으면 None.

    잠금 파일에 든 키가 잠겨 있으면 None입니다: .env나 환경 변수로 넘어가지 않습니다
    (잠근 키가 다른 길로 읽히면 잠금이 뜻이 없음).
    """
    if name in SECRET_NAMES and name in _locked_names(env_path):
        return keylock.get(lock_path(env_path), name)
    return _read_plain(name, env_path)


def _read_plain(name: str, env_path: Path | None = None) -> str | None:
    env_path = _env_path(env_path)
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == name:
                value = value.strip().strip('"').strip("'")
                return value or None
    return os.environ.get(name) or None


def mask_key(value: str | None) -> str:
    """키를 화면에 보여야 할 때 앞 4자리만 남깁니다."""
    if not value:
        return "(없음)"
    return value[:4] + "…"


def key_shape_ok(name: str, value: str) -> bool:
    """설정 화면에서 키를 다른 칸에 넣은 것을 막습니다 (2026-11-13: 허브 키가 OpenAI 칸에 저장됐음).

    인터넷 없이 앞머리만 봅니다: Anthropic 키는 «sk-ant-», OpenAI 키는 «sk-»(Anthropic 것 제외),
    허브 키는 «sk-»가 아닌 것. 모양만 맞는 틀린 키는 질문을 보낼 때 드러납니다 (LLM_AUTH).
    """
    value = value.strip()
    if name == "ANTHROPIC_API_KEY":
        return value.startswith("sk-ant-")
    if name == "OPENAI_API_KEY":
        return value.startswith("sk-") and not value.startswith("sk-ant-")
    if name == "JEJU_HUB_KEY":
        return not value.startswith("sk-")
    return True


def write_env(name: str, value: str, env_path: Path | None = None) -> None:
    """값 하나를 넣거나 바꿉니다 (설정 화면의 키 저장). 빈 값이면 지웁니다.

    잠금 파일이 있으면 AI·허브 키는 거기에만 씁니다 (잠겨 있으면 keylock.Locked). 같은 이름이 .env에
    글자 그대로 남아 있으면 지웁니다. 잠금 파일이 없거나 비밀이 아닌 값(허브 한도)은 .env에 씁니다.
    """
    if name not in KEY_NAMES:
        raise ValueError(f"저장할 수 없는 이름입니다: {name}")
    if name in SECRET_NAMES and keylock.exists(lock_path(env_path)):
        keylock.put(lock_path(env_path), name, value)
        value = ""  # .env에는 남기지 않음
    _write_plain(name, value, env_path)


def _write_plain(name: str, value: str, env_path: Path | None = None) -> None:
    """.env에 한 줄을 넣거나 바꿉니다. 다른 줄은 그대로 둡니다. 빈 값이면 그 줄을 지웁니다."""
    env_path = _env_path(env_path)
    if not value.strip() and not env_path.exists():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() != name]
    if value.strip():
        kept.append(f"{name}={value.strip()}")
    env_path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def saved_keys(env_path: Path | None = None) -> list[str]:
    """저장된 키 이름: 잠금 파일에 든 것과 .env에 글자 그대로 있는 것.

    환경 변수로만 있는 것은 오름이 지울 수 없어 세지 않습니다.
    """
    found = set(_plain_keys(env_path)) | set(_locked_names(env_path))
    return [n for n in SECRET_NAMES if n in found]


def _plain_keys(env_path: Path | None = None) -> list[str]:
    """.env 파일에 글자 그대로 적혀 있는 키 이름."""
    env_path = _env_path(env_path)
    if not env_path.exists():
        return []
    found = set()
    for line in env_path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() in SECRET_NAMES and value.strip().strip('"').strip("'"):
            found.add(key.strip())
    return [n for n in SECRET_NAMES if n in found]


def remove_keys(env_path: Path | None = None) -> int:
    """AI·허브 키를 모두 지우고 지운 개수를 돌려줍니다 (설정 화면의 «키 지우기»).

    센터 담당자가 PC를 반납하거나 넘길 때 씁니다. 허브 한도 숫자 같은 다른 줄은 그대로 둡니다.
    잠금 파일이 있으면 풀려 있어야 하고(아니면 keylock.Locked, 아무것도 지우지 않음), 파일째 지웁니다:
    다음에 키를 넣을 때 암호를 새로 정합니다.
    """
    names = saved_keys(env_path)
    keylock.destroy(lock_path(env_path))  # 잠겨 있으면 여기서 멈춤
    for name in _plain_keys(env_path):
        _write_plain(name, "", env_path)
    return len(names)
