"""Claude 클라이언트와 프롬프트 파일 읽기. 프롬프트 문장은 prompts/ 파일에 둡니다 (프롬프트 설계 6장).

키는 .env의 ANTHROPIC_API_KEY만 읽고, 화면·로그에는 config.mask_key로만 보입니다.
키가 없거나 anthropic 패키지를 쓸 수 없으면 None → 폼 모드.
"""

from __future__ import annotations

from functools import lru_cache

import yaml

from oreum.config import PROMPTS_DIR, read_env

TIMEOUT_SECONDS = 30  # 한 번의 API 호출 상한 (루프 전체 상한은 rules.plan.max_seconds)


@lru_cache(maxsize=8)
def load_prompt(name: str) -> str:
    """«plan.v1» → prompts/plan.v1.md 내용."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


@lru_cache(maxsize=4)
def tool_descriptions(version: str = "v1") -> dict[str, str]:
    with (PROMPTS_DIR / f"tools.{version}.yaml").open(encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache(maxsize=1)
def model_options() -> dict[str, dict]:
    """설정 화면의 모델 목록 (models.yaml): id → {name, cost}."""
    with (PROMPTS_DIR.parent / "models.yaml").open(encoding="utf-8") as f:
        return {m["id"]: m for m in yaml.safe_load(f)}


def make_client():
    """Anthropic 클라이언트. 키가 없으면 None (판정은 LLM과 무관하므로 폼 모드로 같은 결과)."""
    key = read_env("ANTHROPIC_API_KEY")
    if not key:
        return None
    import anthropic

    return anthropic.Anthropic(api_key=key, timeout=TIMEOUT_SECONDS, max_retries=1)
