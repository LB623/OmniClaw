import os
from dataclasses import dataclass
from typing import Any, Literal

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel

load_dotenv()

ProviderKind = Literal["openai_compatible", "anthropic", "ollama"]


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    kind: ProviderKind
    api_key_env: str | None
    base_url_env: str | None
    default_base_url: str | None = None


PROVIDER_REGISTRY: dict[str, ProviderSpec] = {
    "openai": ProviderSpec(
        "openai", "openai_compatible", "OPENAI_API_KEY", "OPENAI_API_BASE"
    ),
    "aliyun": ProviderSpec(
        "aliyun",
        "openai_compatible",
        "OPENAI_API_KEY",
        "ALIYUN_BASE_URL",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    ),
    "dashscope": ProviderSpec(
        "dashscope",
        "openai_compatible",
        "OPENAI_API_KEY",
        "DASHSCOPE_BASE_URL",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    ),
    "deepseek": ProviderSpec(
        "deepseek",
        "openai_compatible",
        "OPENAI_API_KEY",
        "DEEPSEEK_BASE_URL",
        "https://api.deepseek.com/v1",
    ),
    "minimax": ProviderSpec(
        "minimax",
        "openai_compatible",
        "OPENAI_API_KEY",
        "MINIMAX_BASE_URL",
        "https://api.minimax.chat/v1",
    ),
    "moonshot": ProviderSpec(
        "moonshot",
        "openai_compatible",
        "OPENAI_API_KEY",
        "MOONSHOT_BASE_URL",
        "https://api.moonshot.cn/v1",
    ),
    "siliconflow": ProviderSpec(
        "siliconflow",
        "openai_compatible",
        "OPENAI_API_KEY",
        "SILICONFLOW_BASE_URL",
        "https://api.siliconflow.cn/v1",
    ),
    "tencent": ProviderSpec(
        "tencent",
        "openai_compatible",
        "OPENAI_API_KEY",
        "TENCENT_BASE_URL",
        "https://api.hunyuan.cloud.tencent.com/v1",
    ),
    "zhipu": ProviderSpec(
        "zhipu",
        "openai_compatible",
        "OPENAI_API_KEY",
        "ZAI_BASE_URL",
        "https://open.bigmodel.cn/api/paas/v4",
    ),
    "other": ProviderSpec(
        "other", "openai_compatible", "OPENAI_API_KEY", "OPENAI_API_BASE"
    ),
    "anthropic": ProviderSpec(
        "anthropic", "anthropic", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"
    ),
    "ollama": ProviderSpec(
        "ollama",
        "ollama",
        None,
        "OLLAMA_BASE_URL",
        "http://localhost:11434",
    ),
}

COMPATIBLE_BASE_URLS = {
    name: spec.default_base_url
    for name, spec in PROVIDER_REGISTRY.items()
    if spec.kind == "openai_compatible" and spec.default_base_url
}


def get_provider_spec(provider_name: str) -> ProviderSpec:
    normalized = provider_name.strip().lower()
    try:
        return PROVIDER_REGISTRY[normalized]
    except KeyError as error:
        raise ValueError(f"不支持的模型提供商: {normalized}") from error


def validate_provider_environment(provider_name: str) -> tuple[bool, str | None]:
    spec = get_provider_spec(provider_name)
    if spec.api_key_env and not os.environ.get(spec.api_key_env):
        return False, spec.api_key_env
    if spec.name == "other" and not os.environ.get("OPENAI_API_BASE"):
        return False, "OPENAI_API_BASE"
    return True, None


def _resolve_base_url(spec: ProviderSpec, explicit_base_url: str | None) -> str | None:
    if explicit_base_url:
        return explicit_base_url

    provider_specific_url = os.environ.get(spec.base_url_env or "")
    if provider_specific_url:
        return provider_specific_url

    # Backward compatibility for existing .env files created before provider-
    # specific URL variables existed. Do not let one provider's global URL
    # contaminate a different provider selected programmatically.
    configured_provider = os.environ.get("DEFAULT_PROVIDER", "").strip().lower()
    if (
        spec.kind == "openai_compatible"
        and spec.name not in {"openai", "other"}
        and configured_provider == spec.name
    ):
        legacy_url = os.environ.get("OPENAI_API_BASE")
        if legacy_url:
            return legacy_url

    return spec.default_base_url


def get_provider(
    provider_name: str = "openai",
    model_name: str = "gpt-4o-mini",
    temperature: float = 0.0,
    base_url: str | None = None,
    api_key: str | None = None,
    **kwargs: Any,
) -> BaseChatModel:
    spec = get_provider_spec(provider_name)

    if spec.kind == "openai_compatible":
        from langchain_openai import ChatOpenAI

        kwargs.setdefault("max_retries", 4)
        kwargs.setdefault("timeout", 60)

        current_api_key = api_key or os.environ.get(spec.api_key_env or "")
        if not current_api_key:
            raise ValueError(
                f"未找到 API Key！请确保 .env 中配置了 {spec.api_key_env}"
            )

        final_base_url = _resolve_base_url(spec, base_url)
        if spec.name == "other" and not final_base_url:
            raise ValueError("DEFAULT_PROVIDER=other 时必须配置 OPENAI_API_BASE")

        return ChatOpenAI(
            model=model_name,
            temperature=temperature,
            api_key=current_api_key,
            base_url=final_base_url,
            **kwargs,
        )

    if spec.kind == "anthropic":
        from langchain_anthropic import ChatAnthropic

        current_api_key = api_key or os.environ.get(spec.api_key_env or "")
        if not current_api_key:
            raise ValueError("未找到 ANTHROPIC_API_KEY 环境变量！")

        return ChatAnthropic(
            model_name=model_name,
            temperature=temperature,
            api_key=current_api_key,
            base_url=base_url or os.environ.get(spec.base_url_env or ""),
            **kwargs,
        )

    from langchain_community.chat_models import ChatOllama

    return ChatOllama(
        model=model_name,
        temperature=temperature,
        base_url=(
            base_url
            or os.environ.get(spec.base_url_env or "")
            or spec.default_base_url
        ),
        **kwargs,
    )
