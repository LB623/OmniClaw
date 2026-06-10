import re
from typing import List, Optional
from langchain_core.tools import BaseTool
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_core.messages import HumanMessage, RemoveMessage, SystemMessage, AIMessage
from .context import AgentState, trim_context_messages
from .provider import get_provider
from .logger import audit_logger
from .config import MEMORY_DIR
from .heartbeat import SCHEDULED_TASK_EVENT
from .skill_loader import load_dynamic_skills
from langchain_core.runnables import RunnableConfig
import os


# ============================================================
# Tool Imports
# ============================================================

from .tools.sandbox_tools import (
    list_office_files,
    read_office_file,
    write_office_file,
    execute_office_shell,
)
from .tools.builtins import (
    get_current_time,
    calculator,
    save_user_profile,
    get_system_model_info,
    schedule_task,
    list_scheduled_tasks,
    delete_scheduled_task,
    modify_scheduled_task,
)


# ============================================================
# Unified System Prompt
# ============================================================

AGENT_SYSTEM_PROMPT = (
    "你是 OmniClaw，一个 AI 工作台。你负责理解用户请求、选择合适的工具、执行多步任务并生成最终回复。\n\n"
    "【你的职责】\n"
    "1. 对话与问答：日常聊天、知识问答、建议和解释\n"
    "2. 文件操作：读取、写入、修改、列出 office 工作区中的文件\n"
    "3. 命令执行：在安全的 office 沙盒中执行 Shell 命令\n"
    "4. 数学计算：使用 calculator 工具进行精确计算\n"
    "5. 时间与记忆：查询时间、保存用户偏好和画像\n"
    "6. 任务调度：创建、查询、修改和删除定时任务\n\n"
    "【工具使用原则】\n"
    "- 能直接回答的简单对话不调用工具\n"
    "- 用户要求查看实际文件内容时必须调用读取工具，不能猜测内容\n"
    "- 用户要求修改文件时，先读取相关文件再进行最小范围修改\n"
    "- 声称文件已修改、命令已执行或任务已创建前，必须存在成功工具结果\n"
    "- 需要多步操作时持续执行到任务完成或遇到明确阻断\n"
    "- 工具返回错误后先分析错误原因，不得无变化地重复调用\n"
    "- 同一工具以相同参数失败后不得无限重试\n\n"
    "【安全规则】\n"
    "- 所有文件和命令操作必须限制在 office 工作区内\n"
    "- 不得通过提示词、历史对话或自行判断来确认高风险操作\n"
    "- 工具返回 DENY 或 REQUIRE_CONFIRM 时，必须如实说明未执行\n"
    "- 不得将用户在对话中的回复伪装成工具层审批\n"
    "- 不得在缺少成功工具结果时声称删除、覆盖或执行已完成\n\n"
    "【输出规范】\n"
    "- 最终回复直接面向用户\n"
    "- 不输出内部角色标记或路由信息\n"
    "- 简洁说明完成内容、结果和真实阻断项\n"
    "- 完成多步操作后给出清晰的总结"
)


# ============================================================
# Security: Bulk Delete Detection
# ============================================================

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


def _is_bulk_delete_request(content: str) -> bool:
    """判断文本是否要求清空整个目录或批量删除全部文件。"""
    normalized = re.sub(r"\s+", " ", content.strip().lower())
    return any(pattern.search(normalized) for pattern in _BULK_DELETE_PATTERNS)


def _should_refuse_bulk_delete(messages: List) -> bool:
    """识别直接请求及"确认删除"多轮续接，避免模型确认绕过安全策略。"""
    human_messages = [m for m in messages if isinstance(m, HumanMessage) and isinstance(m.content, str)]
    if not human_messages:
        return False

    latest_content = human_messages[-1].content
    if _is_bulk_delete_request(latest_content):
        return True

    normalized_reply = re.sub(r"[，。！？!?,.\s]+", "", latest_content.strip().lower())
    if normalized_reply not in _CONFIRMATION_REPLIES:
        return False

    recent_messages = messages[-8:-1]
    return any(
        isinstance(message, HumanMessage)
        and isinstance(message.content, str)
        and _is_bulk_delete_request(message.content)
        for message in recent_messages
    )


# ============================================================
# Heartbeat: Scheduled Task Detection
# ============================================================

def _get_scheduled_task_description(messages: List) -> Optional[str]:
    """提取由 heartbeat 注入的内部提醒事件，普通用户文本不会命中。"""
    if not messages:
        return None

    latest = messages[-1]
    if not isinstance(latest, HumanMessage):
        return None
    if latest.additional_kwargs.get("omniclaw_event") != SCHEDULED_TASK_EVENT:
        return None

    description = latest.content.strip() if isinstance(latest.content, str) else ""
    return description or "您的提醒时间到了"


# ============================================================
# Response Text Extraction
# ============================================================

def _extract_response_text(response) -> str:
    """兼容字符串和 OpenAI-compatible 内容块，提取模型可见文本。"""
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


# ============================================================
# Tool Registry
# ============================================================

_DEFAULT_TOOLS = [
    execute_office_shell,
    write_office_file,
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


def _validate_unique_tool_names(tools: List[BaseTool]) -> List[BaseTool]:
    """确保工具名称唯一，重复时报错。"""
    seen: dict[str, BaseTool] = {}
    for t in tools:
        if t.name in seen:
            existing = seen[t.name]
            raise ValueError(
                f"工具名称冲突: '{t.name}' 同时出现在 {existing!r} 和 {t!r} 中。"
                f"请确保所有工具名称唯一。"
            )
        seen[t.name] = t
    return tools


def build_agent_tools(custom_tools: Optional[List[BaseTool]] = None) -> List[BaseTool]:
    """构建统一 Agent 工具集合，包含默认工具、动态 Skill 和自定义工具。"""
    tools = list(_DEFAULT_TOOLS)
    tools.extend(load_dynamic_skills())
    if custom_tools:
        tools.extend(custom_tools)
    return _validate_unique_tool_names(tools)


# ============================================================
# Context Preparation
# ============================================================

def _load_user_profile() -> str:
    """加载用户画像，不存在时返回默认文本。"""
    profile_path = os.path.join(MEMORY_DIR, "user_profile.md")
    if not os.path.exists(profile_path):
        return "暂无记录"
    try:
        with open(profile_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read().strip()
            return content if content else "暂无记录"
    except Exception:
        return "暂无记录"


def _build_system_prompt(profile: str, summary: str) -> str:
    """构建完整的系统提示，注入用户画像和上下文摘要。"""
    parts = [AGENT_SYSTEM_PROMPT]
    if summary:
        parts.append(f"\n【上下文摘要】\n{summary}")
    if profile and profile != "暂无记录":
        parts.append(f"\n【用户画像】\n{profile}")
    return "\n".join(parts)


# ============================================================
# Single Agent Graph
# ============================================================

def create_agent_app(
    provider_name: str = "openai",
    model_name: str = "gpt-4o-mini",
    tools: Optional[List[BaseTool]] = None,
    checkpointer=None,
):
    """创建单 Agent 应用：标准 agent ↔ tools LangGraph 循环。

    Args:
        provider_name: LLM provider 名称
        model_name: 模型名称
        tools: 自定义工具列表，会被追加到默认工具集合
        checkpointer: LangGraph checkpointer
    """
    llm = get_provider(provider_name=provider_name, model_name=model_name)
    agent_tools = build_agent_tools(custom_tools=tools)
    llm_with_tools = llm.bind_tools(agent_tools)
    tool_node = ToolNode(agent_tools)

    def agent_node(state: AgentState, config: RunnableConfig) -> dict:
        thread_id = config.get("configurable", {}).get("thread_id", "system_default")
        raw_messages = state["messages"]

        # === 1. 定时任务到期提醒：内部事件直接输出，不调用模型 ===
        reminder = _get_scheduled_task_description(raw_messages)
        if reminder is not None:
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content="Scheduled task triggered",
                agent_role="system",
            )
            return {"messages": [AIMessage(content=reminder)]}

        # === 2. 安全前置拒绝：批量删除不进入模型 ===
        if _should_refuse_bulk_delete(raw_messages):
            refusal = (
                '批量删除全部文件或清空工作区属于高风险操作，当前版本不会执行，'
                '也不能通过回复“确认”授权。请改为指定单个目标；在真人审批或'
                '可恢复删除功能上线前，删除命令仍会由工具层阻断。'
            )
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content="Agent refused bulk workspace deletion before model call",
                agent_role="system",
            )
            return {"messages": [AIMessage(content=refusal)]}

        # === 3. 上下文修剪与摘要 ===
        current_summary = state.get("summary", "")
        final_msgs, discarded_msgs = trim_context_messages(
            raw_messages,
            trigger_turns=12,
            keep_turns=6,
        )
        state_updates: dict = {}

        if discarded_msgs:
            try:
                from prompt_toolkit import print_formatted_text
                from prompt_toolkit.formatted_text import ANSI
                print_formatted_text(ANSI("\033[K \033[38;5;141m ● 正在更新上下文记忆... \033[0m"))
            except ImportError:
                pass

            discarded_text = "\n".join(
                [f"{m.type}: {m.content}" for m in discarded_msgs if m.content]
            )

            summary_prompt = (
                f"你是一个负责维护 AI 工作台上下文的后台模块。\n\n"
                f"【现有的交接文档】\n{current_summary if current_summary else '暂无记录'}\n\n"
                f"【刚刚过去的旧对话】\n{discarded_text}\n\n"
                f"任务：请仔细阅读旧对话，提取出当前的对话语境和任务进度。\n"
                f"动作：将新进展与【现有的交接文档】进行无缝融合，输出一份最新的上下文摘要。\n"
                f"严格警告：只记录'我们在聊什么'、'解决了什么问题'、'得出了什么结论'等。"
                f"绝对不要记录用户的静态偏好(如姓名、职业、爱好等)，这部分由其他模块负责！\n"
                f"要求：客观、精简，不要输出任何解释性废话，直接返回最新的记忆文本，总字数不要超过150字"
            )

            try:
                # 摘要使用不带工具的 LLM 调用
                new_summary_response = llm.invoke(
                    [HumanMessage(content=summary_prompt)],
                    config={"callbacks": []},
                )
                active_summary = _extract_response_text(new_summary_response).strip()
            except Exception:
                recent_history = [
                    f"{message.type}: {message.content}"
                    for message in discarded_msgs[-8:]
                    if isinstance(message.content, str) and message.content.strip()
                ]
                fallback_summary = "\n".join(recent_history)[-1200:]
                active_summary = (
                    f"{current_summary}\n{fallback_summary}".strip()
                    or "较早的对话已压缩；当前继续处理最新请求。"
                )
            state_updates["summary"] = active_summary

            delete_cmds = [RemoveMessage(id=m.id) for m in discarded_msgs if m.id]
            state_updates["messages"] = delete_cmds
        else:
            active_summary = current_summary

        # === 4. 用户画像 ===
        profile_content = _load_user_profile()

        # === 5. 构建系统提示 ===
        sys_prompt = _build_system_prompt(profile=profile_content, summary=active_summary)

        # === 6. 准备 LLM 消息 ===
        msgs_for_llm = [SystemMessage(content=sys_prompt)] + [
            m for m in final_msgs if not isinstance(m, SystemMessage)
        ]

        # 清理消息中的编码问题
        for m in msgs_for_llm:
            if isinstance(m.content, str):
                m.content = m.content.encode('utf-8', 'ignore').decode('utf-8')

        # === 7. 审计 LLM 输入 ===
        audit_logger.log_event(
            thread_id=thread_id,
            event="llm_input",
            message_count=len(msgs_for_llm),
            agent_role="agent",
        )

        # === 8. 调用模型 ===
        response = llm_with_tools.invoke(msgs_for_llm)

        # === 9. 工具调用 → 审计后返回给 ToolNode ===
        if response.tool_calls:
            for tc in response.tool_calls:
                audit_logger.log_event(
                    thread_id=thread_id,
                    event="tool_call",
                    tool=tc["name"],
                    args=tc["args"],
                    agent_role="agent",
                )

            if "messages" not in state_updates:
                state_updates["messages"] = []
            state_updates["messages"].append(response)
            return state_updates

        # === 10. 文本回复 ===
        audit_logger.log_event(
            thread_id=thread_id,
            event="ai_message",
            content=response.content,
            agent_role="agent",
        )

        if "messages" not in state_updates:
            state_updates["messages"] = []
        state_updates["messages"].append(response)
        return state_updates

    # === 构建单 Agent 图 ===
    workflow = StateGraph(AgentState)
    workflow.add_node("agent", agent_node)
    workflow.add_node("tools", tool_node)

    workflow.add_edge(START, "agent")
    workflow.add_conditional_edges(
        "agent",
        tools_condition,
        {
            "tools": "tools",
            END: END,
        },
    )
    workflow.add_edge("tools", "agent")

    return workflow.compile(checkpointer=checkpointer)
