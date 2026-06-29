import asyncio

from langchain_core.messages import AIMessage, ToolMessage

from ..artifact_store import compact_tool_messages
from ..context import AgentState
from ..logger import audit_logger
from .tool_budget import (
    _FINALIZATION_TOOL_NAMES,
    tool_budget,
    tool_budget_state,
    tool_cost,
)


class AgentToolExecutor:
    def __init__(self, tools_by_name: dict):
        self.tools_by_name = tools_by_name

    def _log_tool_results(self, result: dict, thread_id: str) -> dict:
        messages = compact_tool_messages(result.get("messages", []))
        result = {**result, "messages": messages}
        for message in messages:
            if isinstance(message, ToolMessage):
                content_str = str(message.content) if message.content else ""
                audit_logger.log_event(
                    thread_id=thread_id,
                    event="tool_result",
                    tool=getattr(message, "name", "unknown"),
                    result_summary=content_str[:500],
                )
        return result

    def _duplicate_fetch_messages(self, state: AgentState) -> list[ToolMessage]:
        messages = state["messages"]
        if not messages or not isinstance(messages[-1], AIMessage):
            return []

        previous_urls = tool_budget_state(messages[:-1])[2]
        duplicate_messages = []
        seen_in_batch = set(previous_urls)
        for call in messages[-1].tool_calls:
            if call.get("name") != "fetch_https_text":
                continue
            url = str(call.get("args", {}).get("url", "")).strip()
            if not url or url not in seen_in_batch:
                seen_in_batch.add(url)
                continue
            duplicate_messages.append(ToolMessage(
                content=(
                    "[ERROR|validation|duplicate_fetch] "
                    "当前用户轮次已经请求过该 URL，"
                    "禁止重复抓取。请使用已有结果生成最终回答。"
                ),
                tool_call_id=call["id"],
                name="fetch_https_text",
            ))
        return duplicate_messages

    def _budget_blocked_messages(self, state: AgentState) -> list[ToolMessage]:
        messages = state["messages"]
        if not messages or not isinstance(messages[-1], AIMessage):
            return []

        budget = tool_budget(messages[:-1])
        total_calls = budget.total_calls
        fetch_count = budget.fetch_count
        consumed_units = budget.consumed_units
        blocked = []
        for call in messages[-1].tool_calls:
            name = call.get("name", "")
            cost = tool_cost(name)
            exceeds_total = total_calls >= budget.max_calls
            exceeds_fetch = (
                name == "fetch_https_text"
                and fetch_count >= budget.max_fetches
            )
            exceeds_units = consumed_units + cost > budget.max_units
            reserve_restricted = (
                budget.reserve_units > 0
                and consumed_units + cost
                > budget.max_units - budget.reserve_units
                and name not in _FINALIZATION_TOOL_NAMES
            )
            if (
                exceeds_total
                or exceeds_fetch
                or exceeds_units
                or reserve_restricted
            ):
                if exceeds_total:
                    reason = "tool_call_limit_exhausted"
                    detail = "本轮工具调用次数预算已用完。"
                elif exceeds_fetch:
                    reason = "https_fetch_limit_exhausted"
                    detail = "本轮 HTTPS 抓取预算已用完。"
                elif exceeds_units:
                    reason = "tool_unit_budget_exhausted"
                    detail = "本轮加权工具预算不足以执行该调用。"
                else:
                    reason = "tool_reserve_restricted"
                    detail = (
                        "当前已进入收尾预算，仅允许读取和验证类工具。"
                    )
                blocked.append(ToolMessage(
                    content=(
                        f"[ERROR|validation|{reason}] "
                        f"当前用户轮次的工具预算已用完或受限。{detail}"
                        "该调用未执行。请使用已有结果收敛最终回答。"
                    ),
                    tool_call_id=call["id"],
                    name=name,
                ))
                continue
            total_calls += 1
            consumed_units += cost
            if name == "fetch_https_text":
                fetch_count += 1
        return blocked

    def _blocked_tool_messages(self, state: AgentState) -> list[ToolMessage]:
        duplicate_messages = self._duplicate_fetch_messages(state)
        duplicate_ids = {
            message.tool_call_id for message in duplicate_messages
        }
        budget_messages = [
            message
            for message in self._budget_blocked_messages(state)
            if message.tool_call_id not in duplicate_ids
        ]
        return [*duplicate_messages, *budget_messages]

    @staticmethod
    def _ordered_tool_messages(
        state: AgentState,
        executed: list,
        blocked: list[ToolMessage],
    ) -> list:
        by_call_id = {
            message.tool_call_id: message
            for message in [*executed, *blocked]
            if isinstance(message, ToolMessage)
        }
        return [
            by_call_id[call["id"]]
            for call in state["messages"][-1].tool_calls
            if call["id"] in by_call_id
        ]

    @staticmethod
    def _tool_result_content(result) -> str:
        if isinstance(result, ToolMessage):
            return str(result.content or "")
        return str(result)

    def _invoke_single_tool(self, call: dict) -> ToolMessage:
        name = call.get("name", "")
        tool = self.tools_by_name.get(name)
        if tool is None:
            return ToolMessage(
                content=f"[ERROR|tool_not_found] 未注册工具: {name}",
                tool_call_id=call["id"],
                name=name,
            )
        try:
            result = tool.invoke(call.get("args", {}))
            return ToolMessage(
                content=self._tool_result_content(result),
                tool_call_id=call["id"],
                name=name,
            )
        except Exception as exc:
            return ToolMessage(
                content=f"[ERROR|tool_exception] {exc}",
                tool_call_id=call["id"],
                name=name,
            )

    async def _ainvoke_single_tool(self, call: dict) -> ToolMessage:
        name = call.get("name", "")
        tool = self.tools_by_name.get(name)
        if tool is None:
            return ToolMessage(
                content=f"[ERROR|tool_not_found] 未注册工具: {name}",
                tool_call_id=call["id"],
                name=name,
            )
        try:
            result = await tool.ainvoke(call.get("args", {}))
            return ToolMessage(
                content=self._tool_result_content(result),
                tool_call_id=call["id"],
                name=name,
            )
        except Exception as exc:
            return ToolMessage(
                content=f"[ERROR|tool_exception] {exc}",
                tool_call_id=call["id"],
                name=name,
            )

    def invoke_tools_with_guard(self, state: AgentState) -> dict:
        blocked = self._blocked_tool_messages(state)
        blocked_ids = {message.tool_call_id for message in blocked}
        executed = [
            self._invoke_single_tool(call)
            for call in state["messages"][-1].tool_calls
            if call["id"] not in blocked_ids
        ]
        return {"messages": self._ordered_tool_messages(state, executed, blocked)}

    async def ainvoke_tools_with_guard(self, state: AgentState) -> dict:
        blocked = self._blocked_tool_messages(state)
        blocked_ids = {message.tool_call_id for message in blocked}
        executed = []
        for call in state["messages"][-1].tool_calls:
            if call["id"] in blocked_ids:
                continue
            executed.append(await self._ainvoke_single_tool(call))
        return {"messages": self._ordered_tool_messages(state, executed, blocked)}

    def tool_node_with_logging(self, state: AgentState, config: dict) -> dict:
        thread_id = config.get("configurable", {}).get("thread_id", "system_default")
        result = self.invoke_tools_with_guard(state)
        return self._log_tool_results(result, thread_id)

    async def async_tool_node_with_logging(
        self,
        state: AgentState,
        config: dict,
        timeout_seconds: float,
    ) -> dict:
        thread_id = config.get("configurable", {}).get(
            "thread_id",
            "system_default",
        )
        result = await asyncio.wait_for(
            self.ainvoke_tools_with_guard(state),
            timeout=timeout_seconds,
        )
        return self._log_tool_results(result, thread_id)
