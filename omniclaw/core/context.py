import json
from dataclasses import dataclass
from typing import TypedDict
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

class AgentState(TypedDict):
    messages: list[BaseMessage]
    summary: str


@dataclass(frozen=True)
class ContextEnvelope:
    total_budget: int
    configured_history_budget: int
    system_tokens: int
    tool_schema_tokens: int
    output_reserve_tokens: int
    safety_margin_tokens: int
    history_budget: int

    @property
    def fixed_tokens(self) -> int:
        return (
            self.system_tokens
            + self.tool_schema_tokens
            + self.output_reserve_tokens
            + self.safety_margin_tokens
        )


def estimate_message_tokens(message: BaseMessage) -> int:
    """估算单条消息 Token 数；tiktoken 不可用时退化为字符启发式。"""
    content = message.content
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False, default=str)
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        content += json.dumps(tool_calls, ensure_ascii=False, default=str)

    try:
        import tiktoken

        encoding = tiktoken.get_encoding("cl100k_base")
        return len(encoding.encode(content)) + 4
    except Exception:
        return max(1, len(content) // 4) + 4


def estimate_messages_tokens(messages: list[BaseMessage]) -> int:
    return sum(estimate_message_tokens(message) for message in messages)


def estimate_tool_schema_tokens(tools: list) -> int:
    """Estimate the request tokens consumed by bound tool definitions."""
    schemas = []
    for tool in tools:
        try:
            input_schema = tool.get_input_schema().model_json_schema()
        except Exception:
            input_schema = {}
        schemas.append({
            "name": getattr(tool, "name", ""),
            "description": getattr(tool, "description", ""),
            "parameters": input_schema,
        })
    if not schemas:
        return 0
    return estimate_message_tokens(
        SystemMessage(content=json.dumps(schemas, ensure_ascii=False, default=str))
    )


def build_context_envelope(
    *,
    model_context_window: int,
    history_budget: int,
    system_message: SystemMessage,
    tools: list,
    output_reserve_tokens: int = 1024,
    safety_margin_percent: int = 10,
) -> ContextEnvelope:
    """Reserve non-history request capacity before selecting conversation turns."""
    if model_context_window <= 0:
        raise ValueError("model_context_window 必须大于 0。")
    if history_budget <= 0:
        raise ValueError("history_budget 必须大于 0。")
    if output_reserve_tokens < 0:
        raise ValueError("output_reserve_tokens 不能小于 0。")
    if not 0 <= safety_margin_percent < 100:
        raise ValueError("safety_margin_percent 必须在 0 到 99 之间。")

    system_tokens = estimate_message_tokens(system_message)
    tool_schema_tokens = estimate_tool_schema_tokens(tools)
    safety_margin_tokens = model_context_window * safety_margin_percent // 100
    effective_history_budget = max(
        1,
        min(
            history_budget,
            (
                model_context_window
                - system_tokens
                - tool_schema_tokens
                - output_reserve_tokens
                - safety_margin_tokens
            ),
        ),
    )
    return ContextEnvelope(
        total_budget=model_context_window,
        configured_history_budget=history_budget,
        system_tokens=system_tokens,
        tool_schema_tokens=tool_schema_tokens,
        output_reserve_tokens=output_reserve_tokens,
        safety_margin_tokens=safety_margin_tokens,
        history_budget=effective_history_budget,
    )


_CONTEXT_TRUNCATION_MARKER = "\n...[内容因上下文预算截断]...\n"


def _truncate_message_content(
    message: BaseMessage,
    target_chars: int,
) -> BaseMessage:
    content = message.content
    if not isinstance(content, str) or len(content) <= target_chars:
        return message
    if target_chars <= len(_CONTEXT_TRUNCATION_MARKER):
        return message.model_copy(update={"content": ""})

    available = target_chars - len(_CONTEXT_TRUNCATION_MARKER)
    head_chars = max(1, available * 2 // 3)
    tail_chars = max(1, available - head_chars)
    truncated = (
        content[:head_chars]
        + _CONTEXT_TRUNCATION_MARKER
        + content[-tail_chars:]
    )
    return message.model_copy(update={"content": truncated})


def _compact_selected_messages(
    messages: list[BaseMessage],
    max_tokens: int,
) -> list[BaseMessage]:
    """仅压缩模型输入副本，保留消息类型和工具调用协议结构。"""
    compacted = list(messages)
    for _ in range(32):
        total_tokens = sum(estimate_message_tokens(message) for message in compacted)
        if total_tokens <= max_tokens:
            break

        candidates = [
            (index, message)
            for index, message in enumerate(compacted)
            if not isinstance(message, SystemMessage)
            and isinstance(message.content, str)
            and message.content
        ]
        if not candidates:
            break

        def priority(item: tuple[int, BaseMessage]) -> tuple[int, int]:
            _, message = item
            type_priority = (
                3 if isinstance(message, ToolMessage)
                else 2 if isinstance(message, AIMessage)
                else 1
            )
            return type_priority, estimate_message_tokens(message)

        index, message = max(candidates, key=priority)
        message_tokens = estimate_message_tokens(message)
        excess = total_tokens - max_tokens
        target_tokens = max(4, message_tokens - excess - 1)
        target_chars = max(
            0,
            int(len(message.content) * target_tokens / max(1, message_tokens)),
        )
        if target_chars >= len(message.content):
            target_chars = len(message.content) // 2
        compacted[index] = _truncate_message_content(message, target_chars)
    return compacted


def trim_context_to_token_budget(
    messages: list[BaseMessage],
    *,
    max_tokens: int,
    keep_recent_turns: int = 2,
) -> tuple[list[BaseMessage], list[BaseMessage]]:
    """按完整对话轮次从新到旧保留消息，避免拆散工具调用链。"""
    if max_tokens <= 0:
        raise ValueError("max_tokens 必须大于 0。")

    first_system = next(
        (message for message in messages if isinstance(message, SystemMessage)),
        None,
    )
    non_system = [
        message for message in messages if not isinstance(message, SystemMessage)
    ]
    if not non_system:
        return ([first_system] if first_system else []), []

    turns: list[list[BaseMessage]] = []
    current_turn: list[BaseMessage] = []
    for message in non_system:
        if isinstance(message, HumanMessage) and current_turn:
            turns.append(current_turn)
            current_turn = [message]
        else:
            current_turn.append(message)
    if current_turn:
        turns.append(current_turn)

    system_tokens = estimate_message_tokens(first_system) if first_system else 0
    available = max(1, max_tokens - system_tokens)
    selected: list[list[BaseMessage]] = []
    selected_tokens = 0
    minimum_turns = min(max(1, keep_recent_turns), len(turns))

    for turn in reversed(turns):
        turn_tokens = sum(estimate_message_tokens(message) for message in turn)
        if len(selected) >= minimum_turns and selected_tokens + turn_tokens > available:
            break
        selected.append(turn)
        selected_tokens += turn_tokens

    selected.reverse()
    discarded_turn_count = len(turns) - len(selected)
    final = ([first_system] if first_system else []) + [
        message for turn in selected for message in turn
    ]
    final = _compact_selected_messages(final, max_tokens)
    discarded = [
        message
        for turn in turns[:discarded_turn_count]
        for message in turn
    ]
    return final, discarded

def trim_context_messages(messages: list[BaseMessage], trigger_turns: int = 8, keep_turns: int = 4) -> tuple[list[BaseMessage], list[BaseMessage]]:
    first_system = next((m for m in messages if isinstance(m, SystemMessage)), None)
    non_system_msgs = [m for m in messages if not isinstance(m, SystemMessage)]

    if not non_system_msgs:
        return ([first_system] if first_system else []), []

    turns: list[list[BaseMessage]] = []
    current_turn: list[BaseMessage] = []

    for msg in non_system_msgs:
        if isinstance(msg, HumanMessage):
            if current_turn:
                turns.append(current_turn)
            current_turn = [msg]
        else:
            current_turn.append(msg)

    if current_turn:
        turns.append(current_turn)

    total_turns = len(turns)

    if total_turns < trigger_turns:
        final_messages = ([first_system] if first_system else []) + non_system_msgs
        return final_messages, []

    recent_turns = turns[-keep_turns:]
    discarded_turns = turns[:-keep_turns]

    final_messages: list[BaseMessage] = []
    if first_system:
        final_messages.append(first_system)
    for turn in recent_turns:
        final_messages.extend(turn)

    discarded_messages: list[BaseMessage] = []
    for turn in discarded_turns:
        discarded_messages.extend(turn)

    return final_messages, discarded_messages
