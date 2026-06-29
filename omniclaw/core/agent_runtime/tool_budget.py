import os
from dataclasses import dataclass
from typing import List, Optional

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


_DEFAULT_MAX_TOOL_CALLS_PER_TURN = 5
_DEFAULT_MAX_HTTPS_FETCHES_PER_TURN = 3
_DEFAULT_TOOL_BUDGET_UNITS = 8
_DEFAULT_TOOL_RESERVE_UNITS = 2
_DEFAULT_TOOL_BUDGET_SOFT_PERCENT = 50

_TOOL_COSTS = {
    "fetch_https_text": 2,
    "execute_office_shell": 3,
    "run_python_file": 3,
    "write_office_file": 2,
    "trash_office_path": 3,
    "save_user_profile": 2,
    "schedule_task": 2,
    "modify_scheduled_task": 2,
    "delete_scheduled_task": 2,
}

_FINALIZATION_TOOL_NAMES = {
    "read_office_file",
    "list_office_files",
    "calculator",
    "get_current_time",
    "get_system_model_info",
    "list_scheduled_tasks",
}

_NON_EXECUTED_TOOL_RESULT_MARKERS = (
    "[ERROR|validation|tool_call_limit_exhausted]",
    "[ERROR|validation|https_fetch_limit_exhausted]",
    "[ERROR|validation|tool_unit_budget_exhausted]",
    "[ERROR|validation|tool_reserve_restricted]",
    "[ERROR|validation|duplicate_fetch]",
)


def current_turn_messages(messages: List) -> list:
    turn_start = 0
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            turn_start = index
            break
    return messages[turn_start:]


def current_turn_tool_calls(messages: List) -> list[dict]:
    calls = []
    for message in current_turn_messages(messages)[1:]:
        if isinstance(message, AIMessage) and message.tool_calls:
            calls.extend(message.tool_calls)
    return calls


def current_turn_executed_tool_calls(messages: List) -> list[dict]:
    calls_by_id = {
        call["id"]: call
        for call in current_turn_tool_calls(messages)
        if call.get("id")
    }
    executed = []
    seen_ids = set()
    for message in current_turn_messages(messages):
        if not isinstance(message, ToolMessage):
            continue
        call_id = message.tool_call_id
        if call_id in seen_ids or call_id not in calls_by_id:
            continue
        content = str(message.content or "")
        if content.startswith(_NON_EXECUTED_TOOL_RESULT_MARKERS):
            continue
        executed.append(calls_by_id[call_id])
        seen_ids.add(call_id)
    return executed


def current_turn_budget_block_reason(messages: List) -> Optional[str]:
    for message in reversed(current_turn_messages(messages)):
        if not isinstance(message, ToolMessage):
            continue
        content = str(message.content or "")
        for marker in _NON_EXECUTED_TOOL_RESULT_MARKERS[:4]:
            if content.startswith(marker):
                return marker.removeprefix(
                    "[ERROR|validation|"
                ).removesuffix("]")
    return None


def tool_budget_state(messages: List) -> tuple[int, int, set[str]]:
    calls = current_turn_executed_tool_calls(messages)
    fetch_urls = {
        str(call.get("args", {}).get("url", "")).strip()
        for call in calls
        if call.get("name") == "fetch_https_text"
        and call.get("args", {}).get("url")
    }
    fetch_count = sum(
        1 for call in calls if call.get("name") == "fetch_https_text"
    )
    return len(calls), fetch_count, fetch_urls


def positive_int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


def non_negative_int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value >= 0 else default


def tool_cost(name: str) -> int:
    return _TOOL_COSTS.get(name, 1)


@dataclass(frozen=True)
class ToolBudget:
    total_calls: int
    fetch_count: int
    consumed_units: int
    max_calls: int
    max_fetches: int
    max_units: int
    reserve_units: int
    soft_percent: int
    blocked_reason: Optional[str]

    @property
    def remaining_calls(self) -> int:
        return max(0, self.max_calls - self.total_calls)

    @property
    def remaining_fetches(self) -> int:
        return max(0, self.max_fetches - self.fetch_count)

    @property
    def remaining_units(self) -> int:
        return max(0, self.max_units - self.consumed_units)

    @property
    def termination_reason(self) -> Optional[str]:
        if self.blocked_reason:
            return self.blocked_reason
        if self.total_calls >= self.max_calls:
            return "tool_call_limit_exhausted"
        if self.fetch_count >= self.max_fetches:
            return "https_fetch_limit_exhausted"
        if self.consumed_units >= self.max_units:
            return "tool_unit_budget_exhausted"
        return None

    @property
    def phase(self) -> str:
        if self.termination_reason:
            return "exhausted"
        if self.remaining_units <= self.reserve_units:
            return "finalization"
        remaining_percent = (self.remaining_units * 100) // self.max_units
        if remaining_percent <= self.soft_percent:
            return "soft_limit"
        return "normal"


def tool_budget(messages: List) -> ToolBudget:
    calls = current_turn_executed_tool_calls(messages)
    total_calls, fetch_count, _ = tool_budget_state(messages)
    max_units = positive_int_env(
        "OMNICLAW_TOOL_BUDGET_UNITS",
        _DEFAULT_TOOL_BUDGET_UNITS,
    )
    reserve_units = min(
        non_negative_int_env(
            "OMNICLAW_TOOL_RESERVE_UNITS",
            _DEFAULT_TOOL_RESERVE_UNITS,
        ),
        max_units - 1,
    )
    soft_percent = min(
        positive_int_env(
            "OMNICLAW_TOOL_BUDGET_SOFT_PERCENT",
            _DEFAULT_TOOL_BUDGET_SOFT_PERCENT,
        ),
        99,
    )
    return ToolBudget(
        total_calls=total_calls,
        fetch_count=fetch_count,
        consumed_units=sum(
            tool_cost(str(call.get("name", "")))
            for call in calls
        ),
        max_calls=positive_int_env(
            "OMNICLAW_MAX_TOOL_CALLS_PER_TURN",
            _DEFAULT_MAX_TOOL_CALLS_PER_TURN,
        ),
        max_fetches=positive_int_env(
            "OMNICLAW_MAX_HTTPS_FETCHES_PER_TURN",
            _DEFAULT_MAX_HTTPS_FETCHES_PER_TURN,
        ),
        max_units=max_units,
        reserve_units=reserve_units,
        soft_percent=soft_percent,
        blocked_reason=current_turn_budget_block_reason(messages),
    )
