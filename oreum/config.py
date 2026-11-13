"""경로와 .env 읽기.

키 값은 이 모듈 밖으로 그대로 내보내지 않고, 화면·로그에는 mask_key()로 앞 4자리만 씁니다.
"""

from __future__ import annotations

import os
from pathlib import Path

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


def read_env(name: str, env_path: Path | None = None) -> str | None:
    """.env에서 값을 읽습니다. 없으면 환경 변수, 그것도 없으면 None."""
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
    """.env에 한 줄을 넣거나 바꿉니다 (설정 화면의 키 저장).

    다른 줄은 그대로 둡니다. 빈 값이면 그 줄을 지웁니다.
    """
    if name not in KEY_NAMES:
        raise ValueError(f"저장할 수 없는 이름입니다: {name}")
    env_path = _env_path(env_path)
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() != name]
    if value.strip():
        kept.append(f"{name}={value.strip()}")
    env_path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def saved_keys(env_path: Path | None = None) -> list[str]:
    """.env 파일에 값이 적혀 있는 키 이름 (환경 변수로만 있는 것은 오름이 지울 수 없어 세지 않음)."""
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
    """.env에서 AI·허브 키를 모두 지우고 지운 개수를 돌려줍니다 (설정 화면의 «키 지우기»).

    센터 담당자가 PC를 반납하거나 넘길 때 씁니다. 허브 한도 숫자 같은 다른 줄은 그대로 둡니다.
    """
    names = saved_keys(env_path)
    for name in names:
        write_env(name, "", env_path)
    return len(names)
