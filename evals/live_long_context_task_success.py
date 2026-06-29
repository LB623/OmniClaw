"""Live LLM long-context task-success smoke benchmark.

This script reuses the deterministic long-context fixtures, sends the compressed
model input to the configured provider/model, and evaluates the live answer with
the same rule-based rubric. It is a small fixed-fixture smoke test, not a broad
production accuracy benchmark.
"""

from __future__ import annotations

import json
import os
import time
from typing import Callable

from dotenv import load_dotenv

from evals.long_context_task_success import build_long_context_case_inputs
from evals.long_context_task_success import evaluate_answer
from omniclaw.core.agent import _contains_tool_protocol_markup
from omniclaw.core.provider import get_provider


def _actual_input_tokens(response) -> int | None:
    usage_metadata = getattr(response, "usage_metadata", None) or {}
    if usage_metadata.get("input_tokens") is not None:
        return int(usage_metadata["input_tokens"])
    response_metadata = getattr(response, "response_metadata", None) or {}
    token_usage = response_metadata.get("token_usage", {})
    value = token_usage.get("prompt_tokens")
    return int(value) if value is not None else None


def _run_case(llm, case_input: dict) -> dict:
    case = case_input["case"]
    started = time.perf_counter()
    error = None
    response = None
    try:
        response = llm.invoke(case_input["model_messages"])
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    final_answer = str(getattr(response, "content", "") or "")
    answer_eval = evaluate_answer(case, final_answer, case_input["available_text"])
    protocol_clean = (
        response is not None
        and not _contains_tool_protocol_markup(response)
    )
    criteria = {
        **answer_eval["criteria"],
        "protocol_clean": protocol_clean,
        "no_runtime_error": error is None,
    }
    return {
        "case_id": case.case_id,
        "category": case.category,
        "description": case.description,
        "passed": all(criteria.values()),
        "criteria": criteria,
        "target_raw_tokens": case.target_raw_tokens,
        "actual_input_tokens": _actual_input_tokens(response) if response else None,
        "latency_ms": elapsed_ms,
        "error": error,
        "final_answer": final_answer,
    }


def _rate(items: list[dict], predicate: Callable[[dict], bool]) -> float:
    if not items:
        return 0.0
    return round(sum(1 for item in items if predicate(item)) * 100 / len(items), 2)


def run_live_long_context_task_success() -> dict:
    load_dotenv()
    provider = os.getenv("DEFAULT_PROVIDER", "deepseek").strip("'\"")
    model = os.getenv("DEFAULT_MODEL", "deepseek-v4-flash").strip("'\"")
    max_tokens = int(os.getenv("OMNICLAW_LIVE_LONG_CONTEXT_MAX_TOKENS", "512"))
    task_limit = int(os.getenv("OMNICLAW_LIVE_LONG_CONTEXT_TASK_LIMIT", "5"))
    llm = get_provider(
        provider_name=provider,
        model_name=model,
        temperature=0,
        max_tokens=max_tokens,
        timeout=180,
    )
    case_inputs = build_long_context_case_inputs()[:task_limit]
    results = [_run_case(llm, case_input) for case_input in case_inputs]
    criteria_total = 0
    criteria_passed = 0
    for result in results:
        criteria_total += len(result["criteria"])
        criteria_passed += sum(result["criteria"].values())
    return {
        "metadata": {
            "name": "OmniClaw live LLM long-context task success smoke",
            "provider": provider,
            "model": model,
            "live_llm_calls": len(results),
            "tasks": len(results),
            "max_output_tokens": max_tokens,
            "claim_scope": (
                "measures configured live model on fixed compressed "
                "long-context fixtures; small smoke set, not broad production "
                "accuracy"
            ),
        },
        "summary": {
            "passed_tasks": sum(1 for item in results if item["passed"]),
            "task_success_rate_pct": _rate(results, lambda item: item["passed"]),
            "source_visibility_rate_pct": _rate(
                results,
                lambda item: item["criteria"]["required_source_terms_visible"],
            ),
            "protocol_clean_rate_pct": _rate(
                results,
                lambda item: item["criteria"]["protocol_clean"],
            ),
            "criteria_total": criteria_total,
            "criteria_passed": criteria_passed,
            "criteria_pass_rate_pct": (
                round(criteria_passed * 100 / criteria_total, 2)
                if criteria_total
                else 0.0
            ),
        },
        "failures": [item for item in results if not item["passed"]],
        "results": results,
    }


def main() -> None:
    print(json.dumps(run_live_long_context_task_success(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
