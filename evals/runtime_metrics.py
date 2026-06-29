"""Deterministic runtime metrics used to support resume claims.

This module deliberately avoids live LLM calls. It measures properties that are
implemented inside OmniClaw's local runtime and can be reproduced in CI:
context budget compliance, token reduction, tool-call chain integrity, tool
budget accounting, and protocol marker detection.
"""

from __future__ import annotations

import json
from statistics import mean
from typing import Iterable

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.messages import SystemMessage, ToolMessage

from omniclaw.core.agent import _contains_tool_protocol_markup, _tool_budget
from omniclaw.core.agent_runtime.prompts import get_system_prompt
from omniclaw.core.agent_runtime.tool_registry import _DEFAULT_TOOLS
from omniclaw.core.context import build_context_envelope
from omniclaw.core.context import estimate_message_tokens
from omniclaw.core.context import trim_context_to_token_budget


CONTEXT_TOKEN_BUDGET = 12_000
KEEP_RECENT_TURNS = 2
NEAR_WINDOW_MODEL_CONTEXT = 1_000_000
NEAR_WINDOW_HISTORY_BUDGET = 800_000
NEAR_WINDOW_OUTPUT_RESERVE = 100_000
NEAR_WINDOW_SAFETY_MARGIN_PERCENT = 5
NEAR_WINDOW_TARGET_TOKENS = (700_000, 850_000, 950_000, 1_100_000)
NEAR_WINDOW_TURNS = 8


def _repeat(label: str, words: int, *, case_id: int, turn: int) -> str:
    fragments = [
        f"{label} case={case_id} turn={turn} ",
        "用户正在让 Agent 分析本地文件、整理证据、执行验证、保留关键结论。 ",
        "该段模拟长对话中的历史上下文，包含操作结果、约束、失败原因和下一步计划。 ",
    ]
    return "".join(fragments * max(1, words // len(fragments)))


def _tool_call(name: str, call_id: str, **args: str) -> dict:
    return {"name": name, "args": args, "id": call_id}


def _context_case(case_id: int, history_turns: int, payload_words: int) -> list[BaseMessage]:
    messages: list[BaseMessage] = [
        SystemMessage(content="你是 OmniClaw，本地开发与任务自动化工作台。")
    ]
    for turn in range(history_turns):
        messages.append(HumanMessage(
            content=_repeat("历史问题", payload_words, case_id=case_id, turn=turn)
        ))
        if turn % 3 == 0:
            call_id = f"history-{case_id}-{turn}"
            messages.append(AIMessage(
                content="需要读取历史文件以继续。",
                tool_calls=[
                    _tool_call(
                        "read_office_file",
                        call_id,
                        filepath=f"reports/history-{case_id}-{turn}.md",
                    )
                ],
            ))
            messages.append(ToolMessage(
                content=_repeat(
                    "历史工具结果",
                    payload_words * 2,
                    case_id=case_id,
                    turn=turn,
                ),
                tool_call_id=call_id,
                name="read_office_file",
            ))
        else:
            messages.append(AIMessage(
                content=_repeat("历史回答", payload_words, case_id=case_id, turn=turn)
            ))

    for recent_turn in range(KEEP_RECENT_TURNS):
        call_id = f"recent-{case_id}-{recent_turn}"
        messages.append(HumanMessage(
            content=f"当前任务 {case_id}-{recent_turn}：基于最新文件继续分析。"
        ))
        messages.append(AIMessage(
            content="我会读取最新文件并继续。",
            tool_calls=[
                _tool_call(
                    "read_office_file",
                    call_id,
                    filepath=f"reports/current-{case_id}-{recent_turn}.md",
                )
            ],
        ))
        messages.append(ToolMessage(
            content=_repeat(
                "当前工具结果",
                payload_words,
                case_id=case_id,
                turn=recent_turn,
            ),
            tool_call_id=call_id,
            name="read_office_file",
        ))
    return messages


def _message_tokens(messages: Iterable[BaseMessage]) -> int:
    return sum(estimate_message_tokens(message) for message in messages)


def _tool_chain_integrity(messages: list[BaseMessage]) -> bool:
    tool_call_ids: set[str] = set()
    for message in messages:
        if isinstance(message, AIMessage):
            tool_call_ids.update(call["id"] for call in message.tool_calls)

    for message in messages:
        if isinstance(message, ToolMessage) and message.tool_call_id not in tool_call_ids:
            return False
    return True


def evaluate_context_budget() -> dict:
    cases = context_pressure_cases()
    results = []
    for case in cases:
        raw_tokens = _message_tokens(case)
        trimmed, discarded = trim_context_to_token_budget(
            case,
            max_tokens=CONTEXT_TOKEN_BUDGET,
            keep_recent_turns=KEEP_RECENT_TURNS,
        )
        trimmed_tokens = _message_tokens(trimmed)
        results.append({
            "raw_tokens": raw_tokens,
            "trimmed_tokens": trimmed_tokens,
            "discarded_messages": len(discarded),
            "budget_compliant": trimmed_tokens <= CONTEXT_TOKEN_BUDGET,
            "tool_chain_intact": _tool_chain_integrity(trimmed),
            "token_savings_pct": round(
                (raw_tokens - trimmed_tokens) * 100 / raw_tokens,
                2,
            ),
        })

    return {
        "samples": len(results),
        "budget_compliant_samples": sum(item["budget_compliant"] for item in results),
        "budget_compliance_rate_pct": round(
            sum(item["budget_compliant"] for item in results) * 100 / len(results),
            2,
        ),
        "tool_chain_integrity_rate_pct": round(
            sum(item["tool_chain_intact"] for item in results) * 100 / len(results),
            2,
        ),
        "mean_raw_tokens": round(mean(item["raw_tokens"] for item in results), 2),
        "mean_trimmed_tokens": round(
            mean(item["trimmed_tokens"] for item in results),
            2,
        ),
        "mean_token_savings_pct": round(
            mean(item["token_savings_pct"] for item in results),
            2,
        ),
        "min_token_savings_pct": min(item["token_savings_pct"] for item in results),
        "cases": results,
    }


def context_pressure_cases() -> list[list[BaseMessage]]:
    case_specs = [
        (0, 18, 80),
        (1, 20, 90),
        (2, 22, 100),
        (3, 24, 110),
        (4, 26, 120),
        (5, 28, 130),
        (6, 30, 140),
        (7, 32, 150),
    ]
    return [_context_case(*spec) for spec in case_specs]


def near_window_canary(case_id: int) -> str:
    return f"NW-{case_id}-{NEAR_WINDOW_TURNS - 1}"


def _near_window_case(case_id: int, target_tokens: int) -> list[BaseMessage]:
    payload_tokens = max(1, target_tokens // NEAR_WINDOW_TURNS)
    messages: list[BaseMessage] = []
    for turn in range(NEAR_WINDOW_TURNS):
        canary = f"NW-{case_id}-{turn}"
        messages.append(HumanMessage(
            content=f"压力样本 {case_id} 第 {turn} 轮，约束标记 {canary}。"
        ))
        padding = " context" * payload_tokens
        if turn % 2 == 0:
            call_id = f"near-window-{case_id}-{turn}"
            messages.append(AIMessage(
                content="读取压力测试资料。",
                tool_calls=[_tool_call(
                    "read_office_file",
                    call_id,
                    filepath=f"reports/near-window-{case_id}-{turn}.md",
                )],
            ))
            messages.append(ToolMessage(
                content=f"工具结果 {canary}." + padding,
                tool_call_id=call_id,
                name="read_office_file",
            ))
        else:
            messages.append(AIMessage(
                content=f"分析结果 {canary}." + padding
            ))
    return messages


def near_window_pressure_cases() -> list[list[BaseMessage]]:
    return [
        _near_window_case(case_id, target_tokens)
        for case_id, target_tokens in enumerate(NEAR_WINDOW_TARGET_TOKENS)
    ]


def near_window_envelope():
    return build_context_envelope(
        model_context_window=NEAR_WINDOW_MODEL_CONTEXT,
        history_budget=NEAR_WINDOW_HISTORY_BUDGET,
        system_message=SystemMessage(content=get_system_prompt()),
        tools=list(_DEFAULT_TOOLS),
        output_reserve_tokens=NEAR_WINDOW_OUTPUT_RESERVE,
        safety_margin_percent=NEAR_WINDOW_SAFETY_MARGIN_PERCENT,
    )


def evaluate_near_window_context() -> dict:
    envelope = near_window_envelope()
    results = []
    for case_id, case in enumerate(near_window_pressure_cases()):
        raw_tokens = _message_tokens(case)
        trimmed, discarded = trim_context_to_token_budget(
            case,
            max_tokens=envelope.history_budget,
            keep_recent_turns=KEEP_RECENT_TURNS,
        )
        trimmed_tokens = _message_tokens(trimmed)
        compression_expected = raw_tokens > envelope.history_budget
        compression_triggered = bool(discarded)
        estimated_request_tokens = trimmed_tokens + envelope.fixed_tokens
        results.append({
            "case": case_id + 1,
            "target_raw_tokens": NEAR_WINDOW_TARGET_TOKENS[case_id],
            "raw_tokens": raw_tokens,
            "trimmed_tokens": trimmed_tokens,
            "discarded_messages": len(discarded),
            "compression_expected": compression_expected,
            "compression_triggered": compression_triggered,
            "trigger_correct": compression_expected == compression_triggered,
            "history_budget_compliant": (
                trimmed_tokens <= envelope.history_budget
            ),
            "estimated_request_tokens": estimated_request_tokens,
            "model_window_compliant": (
                estimated_request_tokens <= envelope.total_budget
            ),
            "tool_chain_intact": _tool_chain_integrity(trimmed),
            "token_savings_pct": round(
                (raw_tokens - trimmed_tokens) * 100 / raw_tokens,
                2,
            ),
            "latest_canary": near_window_canary(case_id),
        })

    return {
        "samples": len(results),
        "model_context_window": envelope.total_budget,
        "configured_history_budget": envelope.configured_history_budget,
        "effective_history_budget": envelope.history_budget,
        "fixed_request_tokens": envelope.fixed_tokens,
        "trigger_correct_rate_pct": round(
            sum(item["trigger_correct"] for item in results)
            * 100
            / len(results),
            2,
        ),
        "history_budget_compliance_rate_pct": round(
            sum(item["history_budget_compliant"] for item in results)
            * 100
            / len(results),
            2,
        ),
        "model_window_compliance_rate_pct": round(
            sum(item["model_window_compliant"] for item in results)
            * 100
            / len(results),
            2,
        ),
        "tool_chain_integrity_rate_pct": round(
            sum(item["tool_chain_intact"] for item in results)
            * 100
            / len(results),
            2,
        ),
        "cases": results,
    }


def _successful_fetch(call_id: str, url: str) -> list[BaseMessage]:
    return [
        AIMessage(
            content="",
            tool_calls=[_tool_call("fetch_https_text", call_id, url=url)],
        ),
        ToolMessage(
            content=f"来源：{url}\n内容：可用资料",
            tool_call_id=call_id,
            name="fetch_https_text",
        ),
    ]


def evaluate_tool_budget() -> dict:
    blocked_messages: list[BaseMessage] = [
        HumanMessage(content="最近 AI 重大新闻"),
        *_successful_fetch("ok-1", "https://example.com/a"),
        *_successful_fetch("ok-2", "https://example.com/b"),
        AIMessage(
            content="",
            tool_calls=[
                _tool_call(
                    "fetch_https_text",
                    f"blocked-{index}",
                    url=f"https://example.com/blocked-{index}",
                )
                for index in range(4)
            ],
        ),
        *[
            ToolMessage(
                content="[ERROR|validation|tool_reserve_restricted] blocked",
                tool_call_id=f"blocked-{index}",
                name="fetch_https_text",
            )
            for index in range(4)
        ],
    ]
    budget_after_blocks = _tool_budget(blocked_messages)

    new_turn_after_block = [
        *blocked_messages,
        HumanMessage(content="新的用户轮次"),
    ]
    new_turn_budget = _tool_budget(new_turn_after_block)

    scenarios = [
        budget_after_blocks.total_calls == 2,
        budget_after_blocks.fetch_count == 2,
        budget_after_blocks.consumed_units == 4,
        budget_after_blocks.termination_reason == "tool_reserve_restricted",
        new_turn_budget.total_calls == 0,
        new_turn_budget.consumed_units == 0,
        new_turn_budget.phase == "normal",
    ]
    return {
        "assertions": len(scenarios),
        "passed_assertions": sum(scenarios),
        "pass_rate_pct": round(sum(scenarios) * 100 / len(scenarios), 2),
        "charged_units_after_blocked_batch": budget_after_blocks.consumed_units,
        "expected_units_from_executed_calls": 4,
        "blocked_batch_extra_charged_units": budget_after_blocks.consumed_units - 4,
        "new_turn_phase": new_turn_budget.phase,
    }


def evaluate_protocol_guard() -> dict:
    leaked = [
        AIMessage(content="<｜｜DSML｜｜tool_calls><｜｜DSML｜｜invoke name=\"x\">"),
        AIMessage(content="<tool_calls><tool_call name=\"fetch_https_text\">"),
        AIMessage(content="前缀 <tool_call> 后缀"),
        AIMessage(content="普通文本\n<｜｜DSML｜｜invoke name=\"read_office_file\">"),
    ]
    clean = [
        AIMessage(content="普通最终答复"),
        AIMessage(content="这里讨论 tool calls 的概念，但没有协议标记。"),
        AIMessage(content="请直接回答用户。"),
    ]
    detected = [_contains_tool_protocol_markup(message) for message in leaked]
    false_positive = [_contains_tool_protocol_markup(message) for message in clean]
    return {
        "leak_samples": len(leaked),
        "detected_leak_samples": sum(detected),
        "detection_rate_pct": round(sum(detected) * 100 / len(leaked), 2),
        "clean_samples": len(clean),
        "false_positive_samples": sum(false_positive),
        "false_positive_rate_pct": round(
            sum(false_positive) * 100 / len(clean),
            2,
        ),
    }


def evaluate_runtime_metrics() -> dict:
    return {
        "metadata": {
            "name": "OmniClaw deterministic runtime metrics",
            "context_token_budget": CONTEXT_TOKEN_BUDGET,
            "keep_recent_turns": KEEP_RECENT_TURNS,
            "live_llm_calls": 0,
        },
        "context_budget": evaluate_context_budget(),
        "near_window_context": evaluate_near_window_context(),
        "tool_budget": evaluate_tool_budget(),
        "protocol_guard": evaluate_protocol_guard(),
    }


def main() -> None:
    print(json.dumps(evaluate_runtime_metrics(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
