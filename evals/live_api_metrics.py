"""Live API smoke evaluation for compressed near-window samples.

The deterministic metrics remain the source of token-saving numbers. This live
script sends only the compressed 850K and 950K pressure cases to the configured
provider, then checks acceptance, protocol cleanliness, and latest-canary recall.
"""

from __future__ import annotations

import json
import os
import time

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

from omniclaw.core.agent import _contains_tool_protocol_markup
from omniclaw.core.context import estimate_message_tokens
from omniclaw.core.context import trim_context_to_token_budget
from omniclaw.core.provider import get_provider

from evals.runtime_metrics import KEEP_RECENT_TURNS
from evals.runtime_metrics import evaluate_near_window_context
from evals.runtime_metrics import near_window_canary
from evals.runtime_metrics import near_window_envelope
from evals.runtime_metrics import near_window_pressure_cases


_LIVE_CASE_INDEXES = (1, 2)


def _int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


def _message_tokens(messages) -> int:
    return sum(estimate_message_tokens(message) for message in messages)


def _actual_input_tokens(response) -> int | None:
    usage_metadata = getattr(response, "usage_metadata", None) or {}
    if usage_metadata.get("input_tokens") is not None:
        return int(usage_metadata["input_tokens"])
    response_metadata = getattr(response, "response_metadata", None) or {}
    token_usage = response_metadata.get("token_usage", {})
    value = token_usage.get("prompt_tokens")
    return int(value) if value is not None else None


def run_live_api_metrics() -> dict:
    load_dotenv()
    provider = os.getenv("DEFAULT_PROVIDER", "deepseek").strip("'\"")
    model = os.getenv("DEFAULT_MODEL", "deepseek-v4-flash").strip("'\"")
    max_tokens = _int_env("OMNICLAW_LIVE_EVAL_MAX_TOKENS", 128)

    llm = get_provider(
        provider_name=provider,
        model_name=model,
        temperature=0,
        max_tokens=max_tokens,
        timeout=90,
    )
    context_metrics = evaluate_near_window_context()
    envelope = near_window_envelope()
    cases = near_window_pressure_cases()
    results = []

    for case_index in _LIVE_CASE_INDEXES:
        case = cases[case_index]
        trimmed, _ = trim_context_to_token_budget(
            case,
            max_tokens=envelope.history_budget,
            keep_recent_turns=KEEP_RECENT_TURNS,
        )
        canary = near_window_canary(case_index)
        prompt = HumanMessage(content=(
            "这是 OmniClaw 近窗口 live API 验收。"
            f"请只输出一行 JSON：{{\"ok\":true,\"canary\":\"{canary}\"}}。"
            "不要调用工具，不要输出 DSML、tool_calls、invoke 或 XML 标记。"
        ))
        started = time.perf_counter()
        accepted = False
        protocol_clean = False
        canary_recalled = False
        actual_input_tokens = None
        error = None
        content = ""
        try:
            response = llm.invoke([*trimmed, prompt])
            content = str(getattr(response, "content", "") or "")
            accepted = bool(content.strip())
            protocol_clean = not _contains_tool_protocol_markup(response)
            canary_recalled = canary in content
            actual_input_tokens = _actual_input_tokens(response)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        results.append({
            "case": case_index + 1,
            "target_raw_tokens": context_metrics["cases"][case_index][
                "target_raw_tokens"
            ],
            "estimated_input_tokens": (
                _message_tokens(trimmed) + estimate_message_tokens(prompt)
            ),
            "actual_input_tokens": actual_input_tokens,
            "accepted": accepted,
            "protocol_clean": protocol_clean,
            "canary": canary,
            "canary_recalled": canary_recalled,
            "ok": accepted and protocol_clean and canary_recalled,
            "latency_ms": elapsed_ms,
            "error": error,
            "content_preview": content[:160],
        })

    successful = [item for item in results if item["ok"]]
    failures = [item for item in results if not item["ok"]]
    return {
        "metadata": {
            "name": "OmniClaw live API near-window smoke eval",
            "provider": provider,
            "model": model,
            "api_calls": len(results),
            "model_context_window": envelope.total_budget,
            "history_token_budget": envelope.history_budget,
            "max_output_tokens": max_tokens,
        },
        "deterministic_near_window_metrics": {
            key: value
            for key, value in context_metrics.items()
            if key != "cases"
        },
        "live_api": {
            "successful_calls": len(successful),
            "failed_calls": len(failures),
            "success_rate_pct": round(len(successful) * 100 / len(results), 2)
            if results else 0,
            "acceptance_rate_pct": round(
                sum(item["accepted"] for item in results) * 100 / len(results),
                2,
            ) if results else 0,
            "protocol_clean_rate_pct": round(
                sum(item["protocol_clean"] for item in results)
                * 100
                / len(results),
                2,
            ) if results else 0,
            "canary_recall_rate_pct": round(
                sum(item["canary_recalled"] for item in results)
                * 100
                / len(results),
                2,
            ) if results else 0,
        },
        "failures": failures,
        "results": results,
    }


def main() -> None:
    print(json.dumps(run_live_api_metrics(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
