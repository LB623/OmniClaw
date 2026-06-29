import pytest

from omniclaw.core.config import (
    DEFAULT_CONTEXT_OUTPUT_RESERVE_TOKENS,
    DEFAULT_CONTEXT_SAFETY_MARGIN_PERCENT,
    DEFAULT_CONTEXT_TOKEN_BUDGET,
    DEFAULT_MODEL_CONTEXT_WINDOW,
    load_context_output_reserve_tokens,
    load_context_safety_margin_percent,
    load_context_token_budget,
    load_model_context_window,
    parse_context_token_budget,
)


@pytest.mark.parametrize("value", ["", "abc", "0", "-1"])
def test_context_token_budget_rejects_non_positive_integer(value):
    with pytest.raises(ValueError, match="必须是正整数"):
        parse_context_token_budget(value)


def test_context_token_budget_accepts_positive_integer():
    assert parse_context_token_budget("32000") == 32000


def test_load_context_token_budget_reads_environment(monkeypatch):
    monkeypatch.setenv("OMNICLAW_CONTEXT_TOKEN_BUDGET", "64000")

    assert load_context_token_budget() == 64000


def test_load_context_token_budget_falls_back_for_invalid_environment(
    monkeypatch,
):
    monkeypatch.setenv("OMNICLAW_CONTEXT_TOKEN_BUDGET", "invalid")

    assert load_context_token_budget() == DEFAULT_CONTEXT_TOKEN_BUDGET


def test_context_envelope_settings_read_environment(monkeypatch):
    monkeypatch.setenv("OMNICLAW_MODEL_CONTEXT_WINDOW", "131072")
    monkeypatch.setenv("OMNICLAW_CONTEXT_OUTPUT_RESERVE_TOKENS", "4096")
    monkeypatch.setenv("OMNICLAW_CONTEXT_SAFETY_MARGIN_PERCENT", "8")

    assert load_model_context_window() == 131072
    assert load_context_output_reserve_tokens() == 4096
    assert load_context_safety_margin_percent() == 8


def test_context_envelope_settings_fall_back_when_invalid(monkeypatch):
    monkeypatch.setenv("OMNICLAW_MODEL_CONTEXT_WINDOW", "invalid")
    monkeypatch.setenv("OMNICLAW_CONTEXT_OUTPUT_RESERVE_TOKENS", "-1")
    monkeypatch.setenv("OMNICLAW_CONTEXT_SAFETY_MARGIN_PERCENT", "100")

    assert load_model_context_window() == DEFAULT_MODEL_CONTEXT_WINDOW
    assert (
        load_context_output_reserve_tokens()
        == DEFAULT_CONTEXT_OUTPUT_RESERVE_TOKENS
    )
    assert (
        load_context_safety_margin_percent()
        == DEFAULT_CONTEXT_SAFETY_MARGIN_PERCENT
    )
