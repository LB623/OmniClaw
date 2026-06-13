import json
from typing import Annotated, TypedDict
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage
from langgraph.graph.message import add_messages

class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    summary: str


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
