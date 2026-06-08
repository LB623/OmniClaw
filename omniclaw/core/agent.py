import json
import re
from typing import List, Optional, Literal
from langchain_core.tools import BaseTool
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_core.messages import HumanMessage, RemoveMessage, SystemMessage, AIMessage, ToolMessage
from pydantic import BaseModel, Field
from .context import AgentState, trim_context_messages
from .provider import get_provider
from .tools.builtins import BUILTIN_TOOLS
from .logger import audit_logger
from .config import MEMORY_DIR
from .skill_loader import load_dynamic_skills
from langchain_core.runnables import RunnableConfig
import os


# ============================================================
# Structured Output for Supervisor Routing
# ============================================================

class RouterDecision(BaseModel):
    """Supervisor 的结构化路由决策。"""
    next_worker: Literal["coder", "researcher", "general", "FINISH"] = Field(
        description="下一个要派发的 Worker 名称，或 FINISH 表示任务完成"
    )
    reason: str = Field(description="为什么选择这个 Worker 的推理过程")
    instructions: str = Field(description="给该 Worker 的具体任务指令")
    direct_response: str = Field(
        default="",
        description="当 next_worker=FINISH 且无需 Worker 参与时，直接给用户的回复内容。仅用于简单对话/问候/拒绝等场景"
    )


# ============================================================
# Tool Partitioning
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

WORKER_TOOL_GROUPS = {
    "coder": [
        execute_office_shell,
        write_office_file,
        read_office_file,
        list_office_files,
    ],
    "researcher": [
        read_office_file,
        list_office_files,
    ],
    "general": lambda: [
        calculator,
        get_current_time,
        save_user_profile,
        get_system_model_info,
        schedule_task,
        list_scheduled_tasks,
        delete_scheduled_task,
        modify_scheduled_task,
    ] + load_dynamic_skills(),
}

WORKER_SYSTEM_PROMPTS = {
    "coder": (
        "你是 OmniClaw 的 Coder Agent，负责在 office 沙盒中编写代码和执行命令。\n\n"
        "【你的职责】\n"
        "1. 根据 Supervisor 的 instructions 完成任务（写文件、执行命令、调试代码）\n"
        "2. 如果任务需要多步操作，先写文件 → 执行测试 → 根据结果修复，循环直到成功\n"
        "3. 完成后给出简洁的总结，说明做了什么、结果是什么\n\n"
        "【核心规则】\n"
        "- 所有操作严格限制在 office 目录内\n"
        "- 返回最终结论即可，不要输出冗长的中间日志"
    ),
    "researcher": (
        "你是 OmniClaw 的 Researcher Agent，负责读取和分析 office 中的文件内容。\n\n"
        "【你的职责】\n"
        "1. 根据 Supervisor 的 instructions 查找、读取、分析文件\n"
        "2. 你是只读角色——不能修改任何文件或执行 shell 命令\n"
        "3. 完成后给出清晰的分析结论\n\n"
        "【核心规则】\n"
        "- 只使用 list_office_files 和 read_office_file 工具\n"
        "- 如果用户需要修改文件，告诉 Supervisor 转派 Coder"
    ),
    "general": (
        "你是 OmniClaw 的 General Agent，负责日常对话、计算、记忆管理和任务调度。\n\n"
        "【你的职责】\n"
        "1. 日常对话：问候、闲聊、简单问答（直接用自然语言回复，不需要调用工具）\n"
        "2. 数学计算（使用 calculator 工具）\n"
        "3. 时间查询（使用 get_current_time 工具）\n"
        "4. 更新用户画像（使用 save_user_profile 工具）\n"
        "5. 管理定时任务（创建、查询、修改、删除）\n"
        "6. 调用外部技能（mode='help' 或 mode='run'）\n\n"
        "【核心规则】\n"
        "- 简单对话直接用自然语言回复，不用强制调用工具\n"
        "- 完成后简洁汇报结果"
    ),
}


# ============================================================
# Worker Subgraph Factory
# ============================================================

def create_worker_subgraph(worker_name: str, tools: List[BaseTool], llm):
    """创建一个 Worker 子图：独立的 agent+tool 双节点闭环。

    子图内部 agent 可以多次调用工具，最终返回文本结论。
    中间的工具调用消息会在返回父图前被清理，只保留最终结论。
    """
    tool_node = ToolNode(tools)
    llm_with_tools = llm.bind_tools(tools)
    sys_prompt = WORKER_SYSTEM_PROMPTS.get(worker_name, "")

    async def worker_agent(state: AgentState, config: RunnableConfig) -> dict:
        thread_id = config.get("configurable", {}).get("thread_id", "system_default")

        # 只取非系统消息 + 当前 Worker 的系统提示
        # 过滤掉 Supervisor 路由消息，避免 Worker LLM 被路由指令干扰
        raw_messages = state["messages"]
        msgs_for_llm = [SystemMessage(content=sys_prompt)] + [
            m for m in raw_messages
            if not isinstance(m, SystemMessage)
            and not (isinstance(m, AIMessage) and m.content and "[Supervisor" in str(m.content))
        ]

        response = await llm_with_tools.ainvoke(msgs_for_llm)

        if response.tool_calls:
            for tc in response.tool_calls:
                audit_logger.log_event(
                    thread_id=thread_id,
                    event="tool_call",
                    tool=tc["name"],
                    args=tc["args"],
                    agent_role=worker_name,
                )
            return {"messages": [response]}

        # 文本回复
        audit_logger.log_event(
            thread_id=thread_id,
            event="ai_message",
            content=response.content,
            agent_role=worker_name,
        )

        # 删除所有 ToolMessage 和带 tool_calls 的 AIMessage（中间步骤）
        cleanup = []
        for m in raw_messages:
            if isinstance(m, ToolMessage) and m.id:
                cleanup.append(RemoveMessage(id=m.id))
            elif isinstance(m, AIMessage) and m.tool_calls and m.id:
                cleanup.append(RemoveMessage(id=m.id))

        return {"messages": cleanup + [response]}

    workflow = StateGraph(AgentState)
    workflow.add_node("agent", worker_agent)
    workflow.add_node("tools", tool_node)
    workflow.add_edge(START, "agent")
    workflow.add_conditional_edges("agent", tools_condition)
    workflow.add_edge("tools", "agent")

    return workflow.compile()


# ============================================================
# Supervisor Graph
# ============================================================

def create_agent_app(
    provider_name: str = "openai",
    model_name: str = "gpt-4o-mini",
    tools: Optional[List[BaseTool]] = None,
    checkpointer = None,
):
    llm = get_provider(provider_name=provider_name, model_name=model_name)

    # Worker 工具
    general_tools = WORKER_TOOL_GROUPS["general"]() if callable(WORKER_TOOL_GROUPS["general"]) else WORKER_TOOL_GROUPS["general"]
    coder_tools = WORKER_TOOL_GROUPS["coder"]
    researcher_tools = WORKER_TOOL_GROUPS["researcher"]

    # 创建 Worker 子图
    coder_subgraph = create_worker_subgraph("coder", coder_tools, llm)
    researcher_subgraph = create_worker_subgraph("researcher", researcher_tools, llm)
    general_subgraph = create_worker_subgraph("general", general_tools, llm)

    # Supervisor 使用普通 LLM 调用 + JSON 解析（兼容所有模型）
    # 不使用 with_structured_output，因为部分模型（如 GLM thinking mode）不支持

    def _parse_supervisor_response(content: str) -> RouterDecision:
        """从 LLM 文本回复中提取 JSON 并解析为 RouterDecision。"""
        code_block_match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', content, re.DOTALL)
        if code_block_match:
            candidate = code_block_match.group(1).strip()
        else:
            json_match = re.search(r'\{[^{}]*"next_worker"[^{}]*\}', content, re.DOTALL)
            if json_match:
                candidate = json_match.group(0)
            else:
                candidate = content.strip()

        try:
            data = json.loads(candidate)
            return RouterDecision(**data)
        except (json.JSONDecodeError, Exception):
            content_lower = content.lower()
            if "coder" in content_lower:
                return RouterDecision(next_worker="coder", reason="检测到 coder 路由", instructions="根据用户需求编写或修改代码")
            elif "researcher" in content_lower:
                return RouterDecision(next_worker="researcher", reason="检测到 researcher 路由", instructions="查找并分析相关文件")
            elif "general" in content_lower:
                return RouterDecision(next_worker="general", reason="检测到 general 路由", instructions="执行通用工具操作")
            else:
                return RouterDecision(next_worker="FINISH", reason="无法解析输出，安全回退",
                    instructions="告知用户处理结果",
                    direct_response="抱歉，我暂时无法处理这个请求，请稍后再试。")

    def supervisor_node(state: AgentState, config: RunnableConfig) -> dict:
        thread_id = config.get("configurable", {}).get("thread_id", "system_default")

        raw_messages = state["messages"]

        # === Auto-FINISH：Worker 已完成任务，跳过 LLM 调用直接结束 ===
        last_worker = state.get("next_worker", "")
        if last_worker in ("coder", "researcher", "general"):
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content=f"Supervisor auto-FINISH after {last_worker} completed",
                agent_role="supervisor",
            )
            return {
                "next_worker": "FINISH",
                "loop_count": 0,
                "messages": [
                    AIMessage(content=f"[Supervisor → FINISH]\n原因: Worker {last_worker} 已完成任务\n指令: 结束")
                ]
            }

        # === 审计：记录最近的 tool_result ===
        if raw_messages:
            recent_tool_msgs = []
            for msg in reversed(raw_messages):
                if msg.type == "tool":
                    recent_tool_msgs.append(msg)
                else:
                    break
            for msg in reversed(recent_tool_msgs):
                audit_logger.log_event(
                    thread_id=thread_id,
                    event="tool_result",
                    tool=msg.name,
                    result_summary=msg.content[:200],
                    agent_role="supervisor",
                )

        # === 上下文修剪 ===
        current_summary = state.get("summary", "")
        final_msgs, discarded_msgs = trim_context_messages(raw_messages, trigger_turns=40, keep_turns=10)
        state_updates = {}

        if discarded_msgs:
            try:
                from prompt_toolkit import print_formatted_text
                from prompt_toolkit.formatted_text import ANSI
                print_formatted_text(ANSI("\033[K \033[38;5;141m ● 正在更新上下文记忆... \033[0m"))
            except ImportError:
                pass
            discarded_text = "\n".join([f"{m.type}: {m.content}" for m in discarded_msgs if m.content])

            summary_prompt = (
                f"你是一个负责维护 AI 工作台上下文的后台模块。\n\n"
                f"【现有的交接文档】\n{current_summary if current_summary else '暂无记录'}\n\n"
                f"【刚刚过去的旧对话】\n{discarded_text}\n\n"
                f"任务：请仔细阅读旧对话，提取出当前的对话语境和任务进度。\n"
                f"动作：将新进展与【现有的交接文档】进行无缝融合，输出一份最新的上下文摘要。\n"
                f"严格警告：只记录'我们在聊什么'、'解决了什么问题'、'得出了什么结论'等。绝对不要记录用户的静态偏好(如姓名、职业、爱好等)，这部分由其他模块负责！\n"
                f"要求：客观、精简，不要输出任何解释性废话，直接返回最新的记忆文本，总字数不要超过150字"
            )

            summary_llm = get_provider(provider_name=provider_name, model_name=model_name)
            new_summary_response = summary_llm.invoke([HumanMessage(content=summary_prompt)], config={"callbacks": []})
            active_summary = new_summary_response.content
            state_updates["summary"] = active_summary

            delete_cmds = [RemoveMessage(id=m.id) for m in discarded_msgs if m.id]
            state_updates["messages"] = delete_cmds
        else:
            active_summary = current_summary

        # === 用户画像 ===
        profile_path = os.path.join(MEMORY_DIR, "user_profile.md")
        profile_content = "暂无记录"
        if os.path.exists(profile_path):
            with open(profile_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read().strip()
                if content:
                    profile_content = content

        # === Supervisor 系统提示（纯路由，不生成回复） ===
        sys_prompt = (
            "你是 OmniClaw 的 Supervisor，负责理解用户意图并分派给合适的 Worker。\n\n"
            "【Worker 列表】\n"
            "- coder: 写代码、执行命令、修改文件、调试\n"
            "- researcher: 读取文件、分析内容、搜索、回答基于文件的问题\n"
            "- general: 日常对话、问答、计算器、时间查询、用户画像、定时任务、技能调用\n\n"
            "【路由规则】\n"
            "1. 写代码/shell/文件操作 → coder\n"
            "2. 文件分析/搜索 → researcher\n"
            "3. 对话/计算/时间/记忆/任务/技能 → general\n\n"
            "【用户画像】\n"
            f"{profile_content}\n\n"
            "【上下文摘要】\n"
            f"{active_summary if active_summary else '暂无'}\n\n"
            "【输出格式 - 严格 JSON】\n"
            "你必须只输出以下 JSON 格式：\n"
            '{"next_worker": "<coder/researcher/general>", "reason": "<简短推理>", "instructions": "<给Worker的任务指令>"}'
        )

        supervisor_msgs = [SystemMessage(content=sys_prompt)] + [
            m for m in final_msgs if not isinstance(m, SystemMessage)
        ]

        for m in supervisor_msgs:
            if isinstance(m.content, str):
                m.content = m.content.encode('utf-8', 'ignore').decode('utf-8')

        audit_logger.log_event(
            thread_id=thread_id,
            event="llm_input",
            message_count=len(supervisor_msgs),
            agent_role="supervisor",
        )

        # 调用 Supervisor LLM 并解析输出为结构化决策
        response = llm.invoke(supervisor_msgs)
        content = response.content if hasattr(response, "content") else str(response)
        decision = _parse_supervisor_response(content)

        # === 死循环保护 ===
        loop_count = state.get("loop_count", 0)
        last_worker = state.get("next_worker", "")

        if decision.next_worker == last_worker and decision.next_worker != "FINISH":
            loop_count += 1
        else:
            loop_count = 1

        if loop_count >= 3:
            decision = RouterDecision(
                next_worker="FINISH",
                reason=f"连续派发 {last_worker} 已达 {loop_count} 次，触发死循环保护",
                instructions="告知用户任务可能遇到困难，建议换一种方式尝试",
            )
            loop_count = 0

        state_updates["next_worker"] = decision.next_worker
        state_updates["loop_count"] = loop_count

        if "messages" not in state_updates:
            state_updates["messages"] = []

        # 添加路由消息
        routing_msg = AIMessage(
            content=(
                f"[Supervisor → {decision.next_worker}]\n"
                f"原因: {decision.reason}\n"
                f"指令: {decision.instructions}"
            )
        )
        state_updates["messages"].append(routing_msg)

        # FINISH 回退（死循环保护/解析失败等异常场景）
        if decision.next_worker == "FINISH" and decision.direct_response:
            state_updates["messages"].append(AIMessage(content=decision.direct_response))

        audit_logger.log_event(
            thread_id=thread_id,
            event="system_action",
            content=f"Supervisor routed to {decision.next_worker}: {decision.reason}",
            agent_role="supervisor",
        )

        return state_updates

    def route_after_supervisor(state: AgentState):
        next_w = state.get("next_worker", "FINISH")
        if next_w == "FINISH":
            return END
        return next_w

    # 组装顶层图
    workflow = StateGraph(AgentState)

    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("coder", coder_subgraph)
    workflow.add_node("researcher", researcher_subgraph)
    workflow.add_node("general", general_subgraph)

    workflow.add_edge(START, "supervisor")

    workflow.add_conditional_edges("supervisor", route_after_supervisor, {
        "coder": "coder",
        "researcher": "researcher",
        "general": "general",
        END: END,
    })

    workflow.add_edge("coder", "supervisor")
    workflow.add_edge("researcher", "supervisor")
    workflow.add_edge("general", "supervisor")

    app = workflow.compile(checkpointer=checkpointer)

    return app
