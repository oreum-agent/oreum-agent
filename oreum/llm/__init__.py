"""Claude 클라이언트와 프롬프트 파일 읽기. 프롬프트 문장은 prompts/ 파일에 둡니다 (프롬프트 설계 6장).

키는 .env의 ANTHROPIC_API_KEY·OPENAI_API_KEY만 읽고, 화면·로그에는 config.mask_key로만 보입니다.
키가 없거나 anthropic 패키지를 쓸 수 없으면 None → 폼 모드.
"""

from __future__ import annotations

from functools import lru_cache

import yaml

from oreum.config import PROMPTS_DIR, read_env

KEY_OF = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}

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
    """설정 화면의 모델 목록 (models.yaml): id → {provider, name, cost}."""
    with (PROMPTS_DIR.parent / "models.yaml").open(encoding="utf-8") as f:
        return {m["id"]: m for m in yaml.safe_load(f)}


def provider_of(model: str) -> str:
    """모델 → 회사 (anthropic | openai). 목록에 없으면 이름으로 짐작합니다."""
    opt = model_options().get(model)
    if opt:
        return opt["provider"]
    return "openai" if model.startswith(("gpt", "o")) else "anthropic"


def default_model(rules_model: str) -> str:
    """키가 있는 회사의 모델.

    rules.yaml 기본 모델의 회사 키가 없고 다른 회사 키만 있으면 그 회사의 첫 모델을 씁니다.
    """
    if read_env(KEY_OF[provider_of(rules_model)]):
        return rules_model
    for model_id, opt in model_options().items():
        if read_env(KEY_OF[opt["provider"]]):
            return model_id
    return rules_model


def make_client(provider: str = "anthropic"):
    """회사별 클라이언트. 키가 없거나 패키지가 없으면 None (판정은 LLM과 무관하므로 폼 모드로 같은 결과)."""
    key = read_env(KEY_OF[provider])
    if not key:
        return None
    try:
        if provider == "openai":
            import openai

            return openai.OpenAI(api_key=key, timeout=TIMEOUT_SECONDS, max_retries=1)
        import anthropic

        return anthropic.Anthropic(api_key=key, timeout=TIMEOUT_SECONDS, max_retries=1)
    except ImportError:
        return None
