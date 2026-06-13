from unittest.mock import patch

import pytest

from omniclaw.core.provider import (
    PROVIDER_REGISTRY,
    get_provider,
    get_provider_spec,
    validate_provider_environment,
)


def test_openai_compatible_provider_uses_connection_retries():
    with patch("langchain_openai.ChatOpenAI") as chat_model:
        get_provider(
            provider_name="other",
            model_name="test-model",
            api_key="test-key",
            base_url="https://example.invalid/v1",
        )

    kwargs = chat_model.call_args.kwargs
    assert kwargs["max_retries"] == 4
    assert kwargs["timeout"] == 60


@pytest.mark.parametrize(
    ("provider_name", "expected_base_url"),
    [
        ("deepseek", "https://api.deepseek.com/v1"),
        ("minimax", "https://api.minimax.chat/v1"),
        ("moonshot", "https://api.moonshot.cn/v1"),
        ("siliconflow", "https://api.siliconflow.cn/v1"),
        ("zhipu", "https://open.bigmodel.cn/api/paas/v4"),
    ],
)
def test_named_openai_compatible_providers_are_constructible(
    provider_name,
    expected_base_url,
):
    with patch("langchain_openai.ChatOpenAI") as chat_model:
        get_provider(
            provider_name=provider_name,
            model_name="test-model",
            api_key="test-key",
        )

    assert chat_model.call_args.kwargs["base_url"] == expected_base_url


def test_registry_is_the_supported_provider_contract():
    for provider_name in PROVIDER_REGISTRY:
        assert get_provider_spec(provider_name).name == provider_name


def test_other_requires_explicit_base_url(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("OPENAI_API_BASE", raising=False)

    valid, missing = validate_provider_environment("other")

    assert not valid
    assert missing == "OPENAI_API_BASE"


def test_legacy_global_base_url_does_not_contaminate_another_provider(monkeypatch):
    monkeypatch.setenv("DEFAULT_PROVIDER", "deepseek")
    monkeypatch.setenv("OPENAI_API_BASE", "https://deepseek-proxy.invalid/v1")

    with patch("langchain_openai.ChatOpenAI") as chat_model:
        get_provider("minimax", "test-model", api_key="test-key")

    assert (
        chat_model.call_args.kwargs["base_url"]
        == "https://api.minimax.chat/v1"
    )


def test_current_provider_accepts_legacy_global_base_url(monkeypatch):
    monkeypatch.setenv("DEFAULT_PROVIDER", "deepseek")
    monkeypatch.setenv("OPENAI_API_BASE", "https://deepseek-proxy.invalid/v1")

    with patch("langchain_openai.ChatOpenAI") as chat_model:
        get_provider("deepseek", "test-model", api_key="test-key")

    assert (
        chat_model.call_args.kwargs["base_url"]
        == "https://deepseek-proxy.invalid/v1"
    )


def test_unknown_provider_is_rejected():
    with pytest.raises(ValueError, match="不支持"):
        get_provider_spec("unknown-provider")
