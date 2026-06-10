from unittest.mock import patch

from omniclaw.core.provider import get_provider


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
