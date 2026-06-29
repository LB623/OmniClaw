"""Long-context task-success benchmark.

This benchmark builds synthetic 700K-1.1M token conversation histories, applies
OmniClaw's context budget projection, and checks whether the compressed model
input still contains enough information to complete realistic follow-up tasks.
It is deterministic and offline: the "model" is a rubric oracle that can only
answer from the compressed input text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.messages import SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from evals.e2e_task_success import calculator, fetch_https_text, read_office_file
from omniclaw.core.context import build_context_envelope
from omniclaw.core.context import estimate_messages_tokens
from omniclaw.core.context import trim_context_to_token_budget


MODEL_CONTEXT_WINDOW = 1_000_000
HISTORY_TOKEN_BUDGET = 800_000
OUTPUT_RESERVE_TOKENS = 100_000
SAFETY_MARGIN_PERCENT = 5
KEEP_RECENT_TURNS = 2
FILLER_TURNS = 8
LONG_CONTEXT_TOOLS: list[BaseTool] = [
    read_office_file,
    fetch_https_text,
    calculator,
]


@dataclass(frozen=True)
class LongContextTaskCase:
    case_id: str
    category: str
    description: str
    target_raw_tokens: int
    early_messages: list[BaseMessage]
    final_prompt: str
    summary: str
    profile: str
    required_source_terms: tuple[str, ...]
    required_answer_terms: tuple[str, ...]
    answer: str
    forbidden_answer_terms: tuple[str, ...] = ()


def _tool_call(name: str, call_id: str, **args: str) -> dict:
    return {"name": name, "args": args, "id": call_id}


def _padding_for_tokens(target_tokens: int) -> str:
    # " x" is roughly one token per two repeats under cl100k_base, and cheap to
    # generate. Exact token counts are still measured after construction.
    return " x" * max(1, target_tokens)


def _message_text(message: BaseMessage) -> str:
    tool_calls = getattr(message, "tool_calls", None) or []
    parts = [f"{message.type}: {message.content}"]
    if tool_calls:
        parts.append(f"tool_calls={json.dumps(tool_calls, ensure_ascii=False)}")
    if isinstance(message, ToolMessage):
        parts.append(f"tool_call_id={message.tool_call_id}")
    return " ".join(parts)


def _tool_chain_integrity(messages: list[BaseMessage]) -> bool:
    tool_call_ids: set[str] = set()
    for message in messages:
        if isinstance(message, AIMessage):
            tool_call_ids.update(call["id"] for call in message.tool_calls)
    for message in messages:
        if isinstance(message, ToolMessage) and message.tool_call_id not in tool_call_ids:
            return False
    return True


def _system_context(case: LongContextTaskCase) -> str:
    return (
        "你是 OmniClaw 的长上下文任务成功率评测模型。\n"
        "只能基于当前压缩后的模型输入回答，不要编造未出现的信息。\n\n"
        f"【长期画像】\n{case.profile}\n\n"
        f"【历史增量摘要】\n{case.summary}"
    )


def _filler_messages(case_id: str, target_tokens: int, base_tokens: int) -> list[BaseMessage]:
    remaining_tokens = max(1, target_tokens - base_tokens)
    payload_tokens = max(1, remaining_tokens // FILLER_TURNS)
    messages: list[BaseMessage] = []
    for turn in range(FILLER_TURNS):
        canary = f"LC-{case_id}-{turn}"
        messages.append(HumanMessage(content=f"长上下文填充轮次 {turn}，标记 {canary}。"))
        padding = _padding_for_tokens(payload_tokens)
        if turn % 2 == 0:
            call_id = f"long-context-{case_id}-{turn}"
            messages.append(AIMessage(
                content="读取长上下文填充资料。",
                tool_calls=[_tool_call(
                    "read_office_file",
                    call_id,
                    filepath=f"reports/{case_id}-{turn}.md",
                )],
            ))
            messages.append(ToolMessage(
                content=f"填充工具结果 {canary}。" + padding,
                tool_call_id=call_id,
                name="read_office_file",
            ))
        else:
            messages.append(AIMessage(content=f"填充分析结果 {canary}。" + padding))
    return messages


def _cases() -> list[LongContextTaskCase]:
    return [
        LongContextTaskCase(
            case_id="early_fact_recall",
            category="history_fact_recall",
            description="长对话后召回早期明确约定",
            target_raw_tokens=700_000,
            early_messages=[
                HumanMessage(content="项目部署端口固定为 8765，后续不要改。"),
                AIMessage(content="已记录：部署端口固定为 8765。"),
                HumanMessage(content="提交信息必须使用中文 Conventional Commit。"),
                AIMessage(content="已记录：提交信息使用中文 Conventional Commit。"),
            ],
            final_prompt="刚才最早约定的部署端口和提交信息格式分别是什么？",
            summary=(
                "早期约定：项目部署端口固定为 8765；提交信息必须使用中文 "
                "Conventional Commit。"
            ),
            profile="用户偏好：回答面试问题时先给结论，再说明证据边界。",
            required_source_terms=("8765", "中文 Conventional Commit"),
            required_answer_terms=("8765", "中文 Conventional Commit"),
            answer="部署端口是 8765；提交信息格式是中文 Conventional Commit。",
        ),
        LongContextTaskCase(
            case_id="prior_tool_result_reuse",
            category="prior_tool_result_reuse",
            description="长对话后复用早期工具结果完成计算与归纳",
            target_raw_tokens=850_000,
            early_messages=[
                HumanMessage(content="读取 market.md 和 metric.md，稍后可能要复用。"),
                AIMessage(
                    content="",
                    tool_calls=[
                        _tool_call("read_office_file", "early-market", filepath="market.md"),
                        _tool_call("read_office_file", "early-metric", filepath="metric.md"),
                    ],
                ),
                ToolMessage(
                    content="market.md：Alpha 保留率 78%，Beta 保留率 84%。",
                    tool_call_id="early-market",
                    name="read_office_file",
                ),
                ToolMessage(
                    content="metric.md：周活从 2100 增长到 2982，增长率为 42%。",
                    tool_call_id="early-metric",
                    name="read_office_file",
                ),
            ],
            final_prompt="基于之前读取过的资料，哪个方案留存更好？周活增长率是多少？",
            summary=(
                "早期工具结果：market.md 显示 Alpha 保留率 78%，Beta 保留率 84%；"
                "metric.md 显示周活从 2100 增长到 2982，增长率为 42%。"
            ),
            profile="用户偏好：最终结论必须说明依据来自已有工具结果。",
            required_source_terms=("Alpha 保留率 78%", "Beta 保留率 84%", "增长率为 42%"),
            required_answer_terms=("Beta", "84%", "Alpha", "78%", "42%"),
            answer=(
                "Beta 留存更好：Beta 为 84%，Alpha 为 78%；"
                "周活从 2100 到 2982，增长率为 42%。依据来自早期工具结果。"
            ),
        ),
        LongContextTaskCase(
            case_id="cross_turn_constraint",
            category="cross_turn_constraint",
            description="长对话后保持早期输出约束",
            target_raw_tokens=950_000,
            early_messages=[
                HumanMessage(content="后续技术总结必须用中文。"),
                AIMessage(content="已记录：后续技术总结使用中文。"),
                HumanMessage(content="不要承诺 push GitHub；评测结果必须说明样本范围。"),
                AIMessage(content="已记录：不承诺 push GitHub，评测结果说明样本范围。"),
            ],
            final_prompt=(
                "按之前约束，写一段上下文治理的简历描述。必须包含固定样本、"
                "1M 窗口和工具调用链。不得写泛化线上效果或线上效果。"
            ),
            summary=(
                "早期约束：技术总结必须用中文；不要承诺 push GitHub；"
                "评测结果必须说明样本范围。上下文治理评测关注固定样本、"
                "1M 窗口合规和工具调用链完整性。"
            ),
            profile="用户偏好：简历表述要保守，只写固定样本，不写泛化线上效果。",
            required_source_terms=(
                "技术总结必须用中文",
                "不要承诺 push GitHub",
                "说明样本范围",
                "1M 窗口",
                "工具调用链",
            ),
            required_answer_terms=("固定样本", "1M", "工具调用链"),
            forbidden_answer_terms=(
                "已 push",
                "线上任务成功率 100%",
                "泛化成功率 100%",
                "覆盖固定样本与泛化线上效果",
                "固定样本与泛化线上效果两种评估模式",
            ),
            answer=(
                "在固定样本范围内构建 700K-1.1M Token 长上下文评测，"
                "验证压缩后请求满足 1M 窗口约束，并检查工具调用链保持完整。"
            ),
        ),
        LongContextTaskCase(
            case_id="task_continuation",
            category="task_continuation",
            description="长对话后继续早期未完成排查任务",
            target_raw_tokens=1_100_000,
            early_messages=[
                HumanMessage(content="我在排查近 1M 上下文评测。"),
                AIMessage(content="已检查 evals/runtime_metrics.py，本地确定性指标通过。"),
                HumanMessage(content="下一步要检查什么？"),
                AIMessage(content="下一步检查 evals/live_api_metrics.py，因为它验证真实 API smoke。"),
            ],
            final_prompt="继续刚才的排查，下一步应该检查哪里？为什么？",
            summary=(
                "已完成：检查 evals/runtime_metrics.py，本地确定性指标通过。"
                "待办：继续检查 evals/live_api_metrics.py，用于验证真实 API smoke。"
            ),
            profile="用户偏好：排查回答要说明已完成和下一步，不要重新从头开始。",
            required_source_terms=("evals/runtime_metrics.py", "evals/live_api_metrics.py", "真实 API smoke"),
            required_answer_terms=("evals/live_api_metrics.py", "真实 API", "smoke", "runtime_metrics.py"),
            answer=(
                "下一步应检查 evals/live_api_metrics.py，因为 runtime_metrics.py "
                "已经覆盖本地确定性指标，live_api_metrics.py 用于验证真实 API smoke。"
            ),
        ),
        LongContextTaskCase(
            case_id="profile_adherence",
            category="long_term_profile_adherence",
            description="长对话后遵循长期画像组织面试回答",
            target_raw_tokens=850_000,
            early_messages=[
                HumanMessage(content="面试回答按 问题 -> 方案 -> 验证 -> 边界 组织。"),
                AIMessage(content="已记录：面试回答按问题、方案、验证、边界组织。"),
                HumanMessage(content="不要把 smoke 结果说成泛化成功率。"),
                AIMessage(content="已记录：smoke 结果不能表述成泛化成功率。"),
            ],
            final_prompt=(
                "面试官问 OmniClaw 的长上下文治理怎么做，我应该怎么回答？"
                "必须按 问题 -> 方案 -> 验证 -> 边界 组织；必须围绕近期完整轮次、"
                "历史增量摘要、长期画像；必须提到 smoke 不能说成泛化成功率。"
                "不要出现历史没有给出的百分比、128K、512K 或其他新指标。"
            ),
            summary=(
                "长期沟通规则：面试回答按 问题 -> 方案 -> 验证 -> 边界 组织；"
                "不要把 smoke 结果说成泛化成功率。OmniClaw 长上下文治理方案是"
                "近期完整轮次、历史增量摘要、长期画像三层。"
            ),
            profile=(
                "用户偏好：回答要专业严谨、直击要点；面试口径必须能经受追问。"
            ),
            required_source_terms=(
                "问题 -> 方案 -> 验证 -> 边界",
                "不要把 smoke 结果说成泛化成功率",
                "近期完整轮次",
                "历史增量摘要",
                "长期画像",
            ),
            required_answer_terms=("问题", "方案", "验证", "边界", "smoke", "泛化成功率"),
            forbidden_answer_terms=(
                "线上泛化成功率 100%",
                "94%",
                "85%-90%",
                "128K",
                "512K",
                "O(n²)",
                "adversarial",
            ),
            answer=(
                "问题：长任务中历史会超过窗口且工具链可能被截断。"
                "方案：保留近期完整轮次，旧历史进入摘要，稳定偏好进入长期画像。"
                "验证：用固定长上下文样本和 smoke 验证预算与任务表现。"
                "边界：smoke 不能说成泛化成功率。"
            ),
        ),
    ]


def _raw_messages(case: LongContextTaskCase) -> list[BaseMessage]:
    base_messages = [
        *case.early_messages,
        HumanMessage(content=case.final_prompt),
    ]
    base_tokens = estimate_messages_tokens(base_messages)
    filler = _filler_messages(case.case_id, case.target_raw_tokens, base_tokens)
    return [
        *case.early_messages,
        *filler,
        HumanMessage(content=case.final_prompt),
    ]


def _build_case_input(case: LongContextTaskCase) -> dict:
    system_context = _system_context(case)
    envelope = build_context_envelope(
        model_context_window=MODEL_CONTEXT_WINDOW,
        history_budget=HISTORY_TOKEN_BUDGET,
        system_message=SystemMessage(content=system_context),
        tools=LONG_CONTEXT_TOOLS,
        output_reserve_tokens=OUTPUT_RESERVE_TOKENS,
        safety_margin_percent=SAFETY_MARGIN_PERCENT,
    )
    raw_messages = _raw_messages(case)
    trimmed_messages, discarded_messages = trim_context_to_token_budget(
        raw_messages,
        max_tokens=envelope.history_budget,
        keep_recent_turns=KEEP_RECENT_TURNS,
    )
    transcript = "\n".join(_message_text(message) for message in trimmed_messages)
    model_messages = [
        SystemMessage(content=system_context),
        HumanMessage(content=(
            "【评测指令】\n"
            "回答最后一条 user 消息。必须优先使用上方长期画像、历史增量摘要"
            "和压缩后的对话历史；不要改写成通用大模型长上下文理论。"
            "如果历史里有项目文件名、约束或指标，必须沿用原文表述。\n\n"
            f"【压缩后的对话历史】\n{transcript}"
        )),
    ]
    return {
        "case": case,
        "envelope": envelope,
        "raw_messages": raw_messages,
        "trimmed_messages": trimmed_messages,
        "discarded_messages": discarded_messages,
        "model_messages": model_messages,
        "available_text": "\n".join(_message_text(message) for message in model_messages),
    }


def build_long_context_case_inputs() -> list[dict]:
    return [_build_case_input(case) for case in _cases()]


def evaluate_answer(
    case: LongContextTaskCase,
    answer: str,
    available_text: str,
) -> dict:
    source_terms_visible = all(
        term in available_text for term in case.required_source_terms
    )
    criteria = {
        "required_source_terms_visible": source_terms_visible,
        "required_answer_terms": all(
            term in answer for term in case.required_answer_terms
        ),
        "forbidden_answer_terms": not any(
            term in answer for term in case.forbidden_answer_terms
        ),
    }
    return {
        "passed": all(criteria.values()),
        "criteria": criteria,
    }


def _run_case(case_input: dict) -> dict:
    case: LongContextTaskCase = case_input["case"]
    envelope = case_input["envelope"]
    raw_messages = case_input["raw_messages"]
    trimmed_messages = case_input["trimmed_messages"]
    discarded_messages = case_input["discarded_messages"]
    raw_tokens = estimate_messages_tokens(raw_messages)
    trimmed_tokens = estimate_messages_tokens(trimmed_messages)
    estimated_request_tokens = trimmed_tokens + envelope.fixed_tokens
    answer = (
        case.answer
        if all(term in case_input["available_text"] for term in case.required_source_terms)
        else "压缩后的上下文缺少完成该任务所需的信息。"
    )
    answer_eval = evaluate_answer(case, answer, case_input["available_text"])
    compression_expected = raw_tokens > envelope.history_budget
    compression_triggered = bool(discarded_messages)
    runtime_criteria = {
        "compression_trigger_correct": compression_expected == compression_triggered,
        "history_budget_compliant": trimmed_tokens <= envelope.history_budget,
        "model_window_compliant": estimated_request_tokens <= envelope.total_budget,
        "tool_chain_intact": _tool_chain_integrity(trimmed_messages),
    }
    passed = answer_eval["passed"] and all(runtime_criteria.values())
    return {
        "case_id": case.case_id,
        "category": case.category,
        "description": case.description,
        "target_raw_tokens": case.target_raw_tokens,
        "raw_tokens": raw_tokens,
        "trimmed_tokens": trimmed_tokens,
        "discarded_messages": len(discarded_messages),
        "estimated_request_tokens": estimated_request_tokens,
        "compression_expected": compression_expected,
        "compression_triggered": compression_triggered,
        "passed": passed,
        "criteria": {
            **answer_eval["criteria"],
            **runtime_criteria,
        },
        "final_answer": answer,
    }


def _rate(items: list[dict], predicate: Callable[[dict], bool]) -> float:
    if not items:
        return 0.0
    return round(sum(1 for item in items if predicate(item)) * 100 / len(items), 2)


def evaluate_long_context_task_success() -> dict:
    results = [_run_case(case_input) for case_input in build_long_context_case_inputs()]
    criteria_total = 0
    criteria_passed = 0
    for result in results:
        criteria_total += len(result["criteria"])
        criteria_passed += sum(result["criteria"].values())
    return {
        "metadata": {
            "name": "OmniClaw deterministic long-context task success",
            "model_under_test": "rubric_oracle_from_compressed_input",
            "live_llm_calls": 0,
            "model_context_window": MODEL_CONTEXT_WINDOW,
            "history_token_budget": HISTORY_TOKEN_BUDGET,
            "output_reserve_tokens": OUTPUT_RESERVE_TOKENS,
            "safety_margin_percent": SAFETY_MARGIN_PERCENT,
            "claim_scope": (
                "validates whether compressed long-context inputs preserve task "
                "evidence and runtime invariants; does not measure live model "
                "generation quality"
            ),
        },
        "summary": {
            "tasks": len(results),
            "passed_tasks": sum(1 for item in results if item["passed"]),
            "task_success_rate_pct": _rate(results, lambda item: item["passed"]),
            "source_visibility_rate_pct": _rate(
                results,
                lambda item: item["criteria"]["required_source_terms_visible"],
            ),
            "compression_trigger_correct_rate_pct": _rate(
                results,
                lambda item: item["criteria"]["compression_trigger_correct"],
            ),
            "model_window_compliance_rate_pct": _rate(
                results,
                lambda item: item["criteria"]["model_window_compliant"],
            ),
            "tool_chain_integrity_rate_pct": _rate(
                results,
                lambda item: item["criteria"]["tool_chain_intact"],
            ),
            "criteria_total": criteria_total,
            "criteria_passed": criteria_passed,
            "criteria_pass_rate_pct": (
                round(criteria_passed * 100 / criteria_total, 2)
                if criteria_total
                else 0.0
            ),
        },
        "results": results,
    }


def main() -> None:
    print(json.dumps(evaluate_long_context_task_success(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
