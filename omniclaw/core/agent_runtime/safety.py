import re
from typing import List, Optional

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ..heartbeat import SCHEDULED_TASK_EVENT


_BULK_DELETE_PATTERNS = (
    re.compile(r"(删除|删掉|移除|清空).{0,12}(所有|全部|整个).{0,8}(文件|文件夹|目录|内容|工作区)"),
    re.compile(r"清空.{0,12}(当前目录|工作区|office)"),
    re.compile(r"(删除|删掉|移除).{0,12}(当前目录|工作区|office).{0,12}(所有|全部|整个)"),
    re.compile(r"(remove|delete|clear|wipe)\s+(all|the entire)\s+(files?|folders?|directory|workspace)"),
)

_CONFIRMATION_REPLIES = {
    "确认", "确认删除", "确定", "是", "是的", "继续", "执行", "同意",
    "confirm", "confirmed", "yes", "proceed",
}

_TOOL_PROTOCOL_MARKERS = (
    "<｜｜DSML｜｜tool_calls>",
    "<｜｜DSML｜｜invoke",
    "<tool_call>",
    "<tool_calls>",
)


def is_bulk_delete_request(content: str) -> bool:
    normalized = re.sub(r"\s+", " ", content.strip().lower())
    return any(pattern.search(normalized) for pattern in _BULK_DELETE_PATTERNS)


def should_refuse_bulk_delete(messages: List) -> bool:
    human_messages = [
        message
        for message in messages
        if isinstance(message, HumanMessage)
        and isinstance(message.content, str)
    ]
    if not human_messages:
        return False

    latest_content = human_messages[-1].content
    if is_bulk_delete_request(latest_content):
        return True

    normalized_reply = re.sub(
        r"[，。！？!?,.\s]+",
        "",
        latest_content.strip().lower(),
    )
    if normalized_reply not in _CONFIRMATION_REPLIES:
        return False

    recent_messages = messages[-8:-1]
    return any(
        isinstance(message, HumanMessage)
        and isinstance(message.content, str)
        and is_bulk_delete_request(message.content)
        for message in recent_messages
    )


def detect_tool_failure_loop(
    messages: List,
    threshold: int = 3,
) -> Optional[str]:
    if len(messages) < threshold * 2:
        return None

    call_map: dict = {}
    for message in messages:
        if isinstance(message, AIMessage) and message.tool_calls:
            for tool_call in message.tool_calls:
                call_map[tool_call["id"]] = (
                    tool_call["name"],
                    tool_call["args"],
                )

    tool_history = []
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        call_info = call_map.get(message.tool_call_id)
        if call_info is None:
            continue
        name, args = call_info
        content = str(message.content) if message.content else ""
        tool_history.append((name, args, content.startswith("[ERROR|")))

    if len(tool_history) < threshold:
        return None

    last_n = tool_history[-threshold:]
    first_name, first_args, _ = last_n[0]
    for name, args, is_error in last_n:
        if name != first_name or args != first_args or not is_error:
            return None

    return (
        f"工具 `{first_name}` 已连续 {threshold} 次以相同参数 `{first_args}` 调用并返回错误。"
        f"请立即停止尝试该操作，分析错误原因，并向用户说明情况寻求帮助。"
    )


def get_scheduled_task_description(messages: List) -> Optional[str]:
    if not messages:
        return None

    latest = messages[-1]
    if not isinstance(latest, HumanMessage):
        return None
    if latest.additional_kwargs.get("omniclaw_event") != SCHEDULED_TASK_EVENT:
        return None

    description = latest.content.strip() if isinstance(latest.content, str) else ""
    return description or "您的提醒时间到了"


def extract_response_text(response) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content or "")

    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") in {"text", "output_text"}:
            text = block.get("text", block.get("content", ""))
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)


def contains_tool_protocol_markup(response) -> bool:
    if getattr(response, "tool_calls", None):
        return False
    text = extract_response_text(response)
    return any(marker in text for marker in _TOOL_PROTOCOL_MARKERS)
