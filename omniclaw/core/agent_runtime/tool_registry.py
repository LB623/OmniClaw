from typing import List, Optional

from langchain_core.tools import BaseTool

from ..skill_loader import load_dynamic_skills
from ..tools.builtins import (
    calculator,
    delete_scheduled_task,
    get_current_time,
    get_system_model_info,
    list_scheduled_tasks,
    modify_scheduled_task,
    save_user_profile,
    schedule_task,
)
from ..tools.sandbox_tools import (
    execute_office_shell,
    fetch_https_text,
    list_office_files,
    read_office_file,
    run_python_file,
    trash_office_path,
    write_office_file,
)


_DEFAULT_TOOLS = [
    fetch_https_text,
    execute_office_shell,
    write_office_file,
    trash_office_path,
    run_python_file,
    read_office_file,
    list_office_files,
    calculator,
    get_current_time,
    save_user_profile,
    get_system_model_info,
    schedule_task,
    list_scheduled_tasks,
    delete_scheduled_task,
    modify_scheduled_task,
]


def validate_unique_tool_names(tools: List[BaseTool]) -> List[BaseTool]:
    seen: dict[str, BaseTool] = {}
    for tool in tools:
        if tool.name in seen:
            existing = seen[tool.name]
            raise ValueError(
                f"工具名称冲突: '{tool.name}' 同时出现在 {existing!r} 和 {tool!r} 中。"
                f"请确保所有工具名称唯一。"
            )
        seen[tool.name] = tool
    return tools


def build_agent_tools(custom_tools: Optional[List[BaseTool]] = None) -> List[BaseTool]:
    tools = list(_DEFAULT_TOOLS)
    tools.extend(load_dynamic_skills())
    if custom_tools:
        tools.extend(custom_tools)
    return validate_unique_tool_names(tools)
