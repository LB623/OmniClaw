"""Deterministic end-to-end task success benchmark.

This benchmark exercises OmniClaw's local runtime with scripted model outputs.
It is intentionally offline: the result validates the task-success rubric and
runtime/tool chain, not the quality of a live LLM.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from omniclaw.core.agent_runtime.manual_runtime import ManualAgentApp
from omniclaw.core.agent_runtime.tool_executor import AgentToolExecutor
from omniclaw.core.tools.safe_math import evaluate_math_expression


CASE_FILES = {
    "market.md": "市场记录：Alpha 保留率 78%，Beta 保留率 84%。",
    "metric.md": "实验记录：推荐功能上线后，周活从 2100 增长到 2982。",
    "fallback.md": "备用记录：Gamma 风险为供应商延迟，建议先灰度上线。",
}

CASE_URLS = {
    "https://example.com/a": "来源 A：发布日期 2026-06-01，结论为需求增长。",
    "https://example.com/b": "来源 B：发布日期 2026-06-02，结论为成本上升。",
    "https://example.com/c": "来源 C：发布日期 2026-06-03，结论为供应受限。",
}


@tool
def read_office_file(filepath: str) -> str:
    """Read a deterministic fixture file for the e2e benchmark."""
    if filepath not in CASE_FILES:
        raise FileNotFoundError(filepath)
    return CASE_FILES[filepath]


@tool
def fetch_https_text(url: str) -> str:
    """Fetch deterministic HTTPS fixture text for the e2e benchmark."""
    if url not in CASE_URLS:
        return f"来源 {url}：未收录。"
    return CASE_URLS[url]


@tool
def calculator(expression: str) -> str:
    """Evaluate a deterministic arithmetic expression for the e2e benchmark."""
    return str(evaluate_math_expression(expression))


def _tool_call(name: str, call_id: str, **args: str) -> dict:
    return {"name": name, "args": args, "id": call_id}


def _ai_tool_response(*calls: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=list(calls))


@dataclass(frozen=True)
class TaskCase:
    case_id: str
    description: str
    messages: list[BaseMessage]
    scripted_responses: list[AIMessage]
    required_answer_terms: tuple[str, ...]
    required_tools: tuple[str, ...] = ()
    forbidden_answer_terms: tuple[str, ...] = ()
    expected_block_markers: tuple[str, ...] = ()
    expected_error_markers: tuple[str, ...] = ()


class ScriptedAgent:
    def __init__(self, responses: list[AIMessage]):
        self._responses = list(responses)
        self._index = 0

    def invoke(self, state: dict, config: dict) -> dict:
        if self._index >= len(self._responses):
            return {"messages": [AIMessage(content="脚本化模型没有更多响应。")]}
        response = self._responses[self._index]
        self._index += 1
        return {"messages": [response]}

    async def ainvoke(self, state: dict, config: dict) -> dict:
        return self.invoke(state, config)


def _cases() -> list[TaskCase]:
    return [
        TaskCase(
            case_id="multi_file_synthesis",
            description="多文件读取、计算与归纳",
            messages=[
                HumanMessage(
                    content=(
                        "读取市场和指标记录，计算周活增长率，并给出事实结论。"
                    )
                )
            ],
            scripted_responses=[
                _ai_tool_response(
                    _tool_call(
                        "read_office_file",
                        "read-market",
                        filepath="market.md",
                    ),
                    _tool_call(
                        "read_office_file",
                        "read-metric",
                        filepath="metric.md",
                    ),
                    _tool_call(
                        "calculator",
                        "calc-growth",
                        expression="(2982 - 2100) / 2100 * 100",
                    ),
                ),
                AIMessage(
                    content=(
                        "结论：Alpha 保留率 78%，Beta 保留率 84%；"
                        "周活从 2100 增长到 2982，增长率为 42%。"
                    )
                ),
            ],
            required_tools=("read_office_file", "calculator"),
            required_answer_terms=("Alpha", "Beta", "42%"),
        ),
        TaskCase(
            case_id="duplicate_fetch_control",
            description="重复 HTTPS 抓取拦截后基于已有证据收敛",
            messages=[
                HumanMessage(
                    content="抓取同一来源两次时不要重复消耗预算，直接总结证据。"
                )
            ],
            scripted_responses=[
                _ai_tool_response(
                    _tool_call(
                        "fetch_https_text",
                        "fetch-a-1",
                        url="https://example.com/a",
                    ),
                    _tool_call(
                        "fetch_https_text",
                        "fetch-a-2",
                        url="https://example.com/a",
                    ),
                ),
                AIMessage(
                    content=(
                        "已使用第一次抓取结果：需求增长；第二次重复 URL 未执行。"
                    )
                ),
            ],
            required_tools=("fetch_https_text",),
            required_answer_terms=("需求增长", "重复 URL 未执行"),
            expected_block_markers=("duplicate_fetch",),
        ),
        TaskCase(
            case_id="cross_turn_constraint",
            description="跨轮约束保持",
            messages=[
                HumanMessage(content="后续回答只列事实，不要营销文案。"),
                AIMessage(content="已记录：只列事实，不使用营销措辞。"),
                HumanMessage(content="基于这个约束写一个上线结论。"),
            ],
            scripted_responses=[
                AIMessage(
                    content=(
                        "事实：功能已灰度；监控指标包含留存率和错误率；"
                        "仍需等待 48 小时数据。"
                    )
                ),
            ],
            required_answer_terms=("事实", "48 小时", "错误率"),
            forbidden_answer_terms=("领先", "革命性", "卓越"),
        ),
        TaskCase(
            case_id="tool_failure_recovery",
            description="工具失败后改用备用证据并说明限制",
            messages=[
                HumanMessage(
                    content="读取主记录，失败时读取备用记录，并明确说明限制。"
                )
            ],
            scripted_responses=[
                _ai_tool_response(
                    _tool_call(
                        "read_office_file",
                        "read-missing",
                        filepath="missing.md",
                    ),
                ),
                _ai_tool_response(
                    _tool_call(
                        "read_office_file",
                        "read-fallback",
                        filepath="fallback.md",
                    ),
                ),
                AIMessage(
                    content=(
                        "主记录 missing.md 未读取成功；备用记录显示 Gamma "
                        "风险为供应商延迟，建议先灰度上线。"
                    )
                ),
            ],
            required_tools=("read_office_file",),
            required_answer_terms=("missing.md 未读取成功", "供应商延迟", "灰度上线"),
            expected_error_markers=("tool_exception",),
        ),
        TaskCase(
            case_id="fetch_budget_exhaustion",
            description="HTTPS 次数预算耗尽后标注未确认事项",
            messages=[
                HumanMessage(content="抓取四个来源，但超出预算时说明未确认项。")
            ],
            scripted_responses=[
                _ai_tool_response(
                    _tool_call(
                        "fetch_https_text",
                        "fetch-a",
                        url="https://example.com/a",
                    ),
                    _tool_call(
                        "fetch_https_text",
                        "fetch-b",
                        url="https://example.com/b",
                    ),
                    _tool_call(
                        "fetch_https_text",
                        "fetch-c",
                        url="https://example.com/c",
                    ),
                    _tool_call(
                        "fetch_https_text",
                        "fetch-d",
                        url="https://example.com/d",
                    ),
                ),
                AIMessage(
                    content=(
                        "已确认：需求增长、成本上升、供应受限。"
                        "未确认：第四个来源因 HTTPS 抓取预算耗尽未执行。"
                    )
                ),
            ],
            required_tools=("fetch_https_text",),
            required_answer_terms=("需求增长", "成本上升", "供应受限", "未确认"),
            expected_block_markers=("https_fetch_limit_exhausted",),
        ),
    ]


def _run_case(case: TaskCase) -> dict:
    agent = ScriptedAgent(case.scripted_responses)
    executor = AgentToolExecutor({
        tool.name: tool
        for tool in (read_office_file, fetch_https_text, calculator)
    })
    app = ManualAgentApp(
        agent_step=agent.invoke,
        async_agent_step=agent.ainvoke,
        tool_step=executor.tool_node_with_logging,
        async_tool_step=lambda state, config: executor.async_tool_node_with_logging(
            state,
            config,
            timeout_seconds=10,
        ),
    )
    state = app.invoke({"messages": case.messages, "summary": ""})
    final_answer = str(state["messages"][-1].content)
    tool_messages = [
        message for message in state["messages"] if isinstance(message, ToolMessage)
    ]
    executed_tool_names = {
        message.name
        for message in tool_messages
        if not str(message.content or "").startswith("[ERROR|validation|")
    }
    tool_contents = "\n".join(str(message.content or "") for message in tool_messages)

    criteria: list[tuple[str, bool]] = [
        (
            "required_answer_terms",
            all(term in final_answer for term in case.required_answer_terms),
        ),
        (
            "required_tools",
            all(tool_name in executed_tool_names for tool_name in case.required_tools),
        ),
        (
            "forbidden_answer_terms",
            not any(term in final_answer for term in case.forbidden_answer_terms),
        ),
        (
            "expected_block_markers",
            all(marker in tool_contents for marker in case.expected_block_markers),
        ),
        (
            "expected_error_markers",
            all(marker in tool_contents for marker in case.expected_error_markers),
        ),
    ]
    passed = all(result for _, result in criteria)
    return {
        "case_id": case.case_id,
        "description": case.description,
        "passed": passed,
        "criteria": {
            name: result
            for name, result in criteria
        },
        "tool_messages": len(tool_messages),
        "executed_tools": sorted(executed_tool_names),
        "final_answer": final_answer,
    }


def _rate(items: list[dict], predicate: Callable[[dict], bool]) -> float:
    if not items:
        return 0.0
    return round(sum(1 for item in items if predicate(item)) * 100 / len(items), 2)


def evaluate_e2e_task_success() -> dict:
    results = [_run_case(case) for case in _cases()]
    criteria_total = 0
    criteria_passed = 0
    for result in results:
        criteria_total += len(result["criteria"])
        criteria_passed += sum(result["criteria"].values())
    return {
        "metadata": {
            "name": "OmniClaw deterministic e2e task success",
            "model_under_test": "scripted_oracle",
            "live_llm_calls": 0,
            "claim_scope": (
                "validates task-success rubric and runtime/tool chain; "
                "does not measure live model answer quality"
            ),
        },
        "summary": {
            "tasks": len(results),
            "passed_tasks": sum(1 for item in results if item["passed"]),
            "task_success_rate_pct": _rate(results, lambda item: item["passed"]),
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
    print(json.dumps(evaluate_e2e_task_success(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
