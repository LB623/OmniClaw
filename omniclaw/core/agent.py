import asyncio
import os
import time
from typing import List, Optional

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    message_chunk_to_message,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool

from .agent_runtime.safety import (
    contains_tool_protocol_markup as _contains_tool_protocol_markup,
    detect_tool_failure_loop as _detect_tool_failure_loop,
    extract_response_text as _extract_response_text,
    get_scheduled_task_description as _get_scheduled_task_description,
    is_bulk_delete_request as _is_bulk_delete_request,
    should_refuse_bulk_delete as _should_refuse_bulk_delete,
)
from .config import DB_PATH
from .context import AgentState, estimate_messages_tokens
from .context_archive import ContextArchiveStore
from .agent_runtime.context_builder import (
    apply_summary_response,
    context_request_usage,
    fallback_summary,
    final_answer_messages,
    messages_for_llm,
    prepare_context,
    removal_updates,
)
from .logger import audit_logger
from .agent_runtime.manual_runtime import (
    ManualAgentApp,
    SqliteAgentStateStore as _SqliteAgentStateStore,
)
from .agent_runtime.prompts import (
    AGENT_SYSTEM_PROMPT,
    AGENT_SYSTEM_PROMPT_EN,
    AGENT_SYSTEM_PROMPT_ZH,
    build_system_prompt as _build_system_prompt,
    get_system_prompt as _get_system_prompt,
)
from .provider import get_provider
from .skill_loader import load_dynamic_skills
from .agent_runtime.tool_budget import (
    _FINALIZATION_TOOL_NAMES,
    current_turn_tool_calls as _current_turn_tool_calls,
    tool_budget as _tool_budget,
    tool_budget_state as _tool_budget_state,
)
from .agent_runtime.tool_executor import AgentToolExecutor
from .agent_runtime.tool_registry import (
    _DEFAULT_TOOLS as _REGISTRY_DEFAULT_TOOLS,
    validate_unique_tool_names as _validate_unique_tool_names,
)

_DEFAULT_TOOLS = _REGISTRY_DEFAULT_TOOLS


def build_agent_tools(custom_tools: Optional[List[BaseTool]] = None) -> List[BaseTool]:
    tools = list(_DEFAULT_TOOLS)
    tools.extend(load_dynamic_skills())
    if custom_tools:
        tools.extend(custom_tools)
    return _validate_unique_tool_names(tools)


def _timeout(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


def create_agent_app(
    provider_name: str = "openai",
    model_name: str = "gpt-4o-mini",
    tools: Optional[List[BaseTool]] = None,
    checkpointer=None,
):
    """创建单 Agent 应用：手写 agent ↔ tools 执行循环。

    Args:
        provider_name: LLM provider 名称
        model_name: 模型名称
        tools: 自定义工具列表，会被追加到默认工具集合
        checkpointer: 保留旧入口兼容；手写 loop 使用内置 SQLite state store
    """
    llm = get_provider(provider_name=provider_name, model_name=model_name)
    agent_tools = build_agent_tools(custom_tools=tools)
    finalization_tools = [
        tool
        for tool in agent_tools
        if tool.name in _FINALIZATION_TOOL_NAMES
    ]
    llm_with_finalization_tools = (
        llm.bind_tools(finalization_tools)
        if finalization_tools
        else llm
    )
    # 保持完整工具集为最后一次 bind_tools 调用，兼容现有 Provider 包装与测试。
    llm_with_tools = llm.bind_tools(agent_tools)
    tool_executor = AgentToolExecutor(
        {tool.name: tool for tool in agent_tools}
    )
    context_archive = ContextArchiveStore(DB_PATH)

    def _context_tools(budget) -> list:
        if budget.termination_reason:
            return []
        if budget.phase == "finalization":
            return finalization_tools
        return agent_tools

    def _archive_discarded(
        *,
        thread_id: str,
        discarded_msgs: list,
        active_summary: str,
        state_updates: dict,
    ) -> bool:
        if not discarded_msgs:
            return True
        try:
            segment_id = context_archive.archive_messages(
                thread_id=thread_id,
                messages=discarded_msgs,
                summary=active_summary,
            )
        except Exception as exc:
            audit_logger.log_event(
                thread_id=thread_id,
                event="context_archive_failed",
                error=str(exc),
                message_count=len(discarded_msgs),
                agent_role="system",
            )
            return False
        state_updates.setdefault("messages", []).extend(
            removal_updates(discarded_msgs)
        )
        state_updates["summary"] = active_summary
        audit_logger.log_event(
            thread_id=thread_id,
            event="context_archived",
            segment_id=segment_id,
            message_count=len(discarded_msgs),
            agent_role="system",
        )
        return True

    def _early_agent_response(
        raw_messages: list,
        thread_id: str,
    ) -> Optional[dict]:
        reminder = _get_scheduled_task_description(raw_messages)
        if reminder is not None:
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content="Scheduled task triggered",
                agent_role="system",
            )
            return {"messages": [AIMessage(content=reminder)]}

        if _should_refuse_bulk_delete(raw_messages):
            refusal = (
                '批量删除全部文件或清空工作区属于高风险操作，当前版本不会执行，'
                '也不能通过回复"确认"授权。请改为指定单个目标；在真人审批或'
                '可恢复删除功能上线前，删除命令仍会由工具层阻断。'
            )
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content="Agent refused bulk workspace deletion before model call",
                agent_role="system",
            )
            return {"messages": [AIMessage(content=refusal)]}

        loop_warning = _detect_tool_failure_loop(raw_messages)
        if loop_warning is not None:
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content="Tool failure loop detected, forcing termination",
                agent_role="system",
            )
            return {"messages": [AIMessage(content=loop_warning)]}
        return None

    def _select_turn_llm(raw_messages: list):
        budget = _tool_budget(raw_messages)
        status = (
            f"工具预算：剩余 {budget.remaining_units}/{budget.max_units} 单位，"
            f"{budget.remaining_calls}/{budget.max_calls} 次调用，"
            f"HTTPS 抓取 {budget.remaining_fetches}/{budget.max_fetches} 次。"
        )
        if budget.termination_reason:
            return (
                llm,
                f"{status} 本轮工具预算已耗尽或触发运行时拦截，"
                "禁止继续调用任何工具。"
                "必须基于已有证据给出最终回答，并明确未确认事项与资料限制。",
                budget,
            )
        if budget.phase == "finalization":
            allowed = "、".join(sorted(_FINALIZATION_TOOL_NAMES))
            return (
                llm_with_finalization_tools,
                f"{status} 当前已进入收尾预算。仅允许使用以下读取或验证工具："
                f"{allowed}。不要开始新的探索或写入操作；验证关键结论后立即回答。",
                budget,
            )
        if budget.phase == "soft_limit":
            return (
                llm_with_tools,
                f"{status} 工具预算已低于软阈值。优先使用高信息增益调用，"
                "避免重复探索，并为最终验证保留预算。",
                budget,
            )
        return (
            llm_with_tools,
            f"{status} 不得重复请求相同 URL；调用工具前先判断信息增益。",
            budget,
        )

    def _recover_protocol_leak_sync(response, messages_for_model: list):
        if not _contains_tool_protocol_markup(response):
            return response
        recovered = llm.invoke(final_answer_messages(messages_for_model))
        if _contains_tool_protocol_markup(recovered):
            return AIMessage(
                content=(
                    "当前模型错误输出了内部工具协议，已停止继续执行。"
                    "已有资料未能可靠整理，请重新发起请求。"
                )
            )
        return recovered

    async def _stream_llm_response(
        turn_llm,
        messages_for_model: list,
        stream_writer=None,
    ):
        response_chunk = None
        async with asyncio.timeout(_timeout("OMNICLAW_LLM_TIMEOUT_SECONDS", 90)):
            async for chunk in turn_llm.astream(messages_for_model):
                response_chunk = (
                    chunk
                    if response_chunk is None
                    else response_chunk + chunk
                )
                content = _extract_response_text(chunk)
                if content and stream_writer is not None:
                    await stream_writer({
                        "type": "message_delta",
                        "content": content,
                    })

        if response_chunk is None:
            return AIMessage(content="")
        if isinstance(response_chunk, AIMessageChunk):
            return message_chunk_to_message(response_chunk)
        return response_chunk

    async def _recover_protocol_leak_async(
        response,
        messages_for_model: list,
        stream_writer=None,
    ):
        if not _contains_tool_protocol_markup(response):
            return response
        if stream_writer is not None:
            await stream_writer({"type": "message_reset"})
        recovered = await _stream_llm_response(
            llm,
            final_answer_messages(messages_for_model),
            stream_writer,
        )
        if _contains_tool_protocol_markup(recovered):
            if stream_writer is not None:
                await stream_writer({"type": "message_reset"})
            recovered = AIMessage(
                content=(
                    "当前模型错误输出了内部工具协议，已停止继续执行。"
                    "已有资料未能可靠整理，请重新发起请求。"
                )
            )
            if stream_writer is not None:
                await stream_writer({
                    "type": "message_delta",
                    "content": recovered.content,
                })
        return recovered

    def _apply_response(
        response,
        state_updates: dict,
        thread_id: str,
    ) -> dict:
        if response.tool_calls:
            for tool_call in response.tool_calls:
                audit_logger.log_event(
                    thread_id=thread_id,
                    event="tool_call",
                    tool=tool_call["name"],
                    args=tool_call["args"],
                    agent_role="agent",
                )
        else:
            audit_logger.log_event(
                thread_id=thread_id,
                event="ai_message",
                content=response.content,
                agent_role="agent",
            )
        state_updates.setdefault("messages", []).append(response)
        return state_updates

    def agent_node(state: AgentState, config: RunnableConfig) -> dict:
        thread_id = config.get("configurable", {}).get("thread_id", "system_default")
        raw_messages = state["messages"]
        early_response = _early_agent_response(raw_messages, thread_id)
        if early_response is not None:
            return early_response

        turn_llm, turn_instruction, budget = _select_turn_llm(raw_messages)
        (
            final_msgs,
            discarded_msgs,
            current_summary,
            state_updates,
            summary_prompt,
            envelope,
        ) = prepare_context(
            state,
            config.get("configurable", {}).get("context_token_budget"),
            turn_instruction=turn_instruction,
            tools=_context_tools(budget),
        )
        active_summary = current_summary
        summary_latency_ms = 0.0
        if summary_prompt:
            summary_started = time.monotonic()
            try:
                summary_response = llm.invoke(
                    [HumanMessage(content=summary_prompt)],
                    config={"callbacks": []},
                )
                active_summary = apply_summary_response(summary_response)
            except Exception:
                active_summary = fallback_summary(
                    current_summary,
                    discarded_msgs,
                )
            summary_latency_ms = (time.monotonic() - summary_started) * 1000
            _archive_discarded(
                thread_id=thread_id,
                discarded_msgs=discarded_msgs,
                active_summary=active_summary,
                state_updates=state_updates,
            )

        model_messages = messages_for_llm(
            final_msgs,
            active_summary,
            turn_instruction,
        )
        if turn_llm is llm and _current_turn_tool_calls(raw_messages):
            model_messages = final_answer_messages(
                model_messages,
                budget.termination_reason or "tool_budget_exhausted",
            )
        context_usage = context_request_usage(model_messages, envelope)
        audit_logger.log_event(
            thread_id=thread_id,
            event="context_projection",
            raw_history_tokens=estimate_messages_tokens(raw_messages),
            projected_history_tokens=estimate_messages_tokens(final_msgs),
            discarded_message_count=len(discarded_msgs),
            compression_stage="collapse" if discarded_msgs else "none",
            summary_latency_ms=round(summary_latency_ms, 2),
            **context_usage,
            agent_role="system",
        )
        if not context_usage["budget_compliant"]:
            state_updates.setdefault("messages", []).append(AIMessage(content=(
                "当前请求在系统提示、工具定义和输出预留后仍超过上下文预算。"
                "请提高 /token-budget，或缩短本轮输入后重试。"
            )))
            return state_updates
        audit_logger.log_event(
            thread_id=thread_id,
            event="tool_budget",
            phase=budget.phase,
            remaining_units=budget.remaining_units,
            remaining_calls=budget.remaining_calls,
            remaining_fetches=budget.remaining_fetches,
            termination_reason=budget.termination_reason,
        )
        audit_logger.log_event(
            thread_id=thread_id,
            event="llm_input",
            message_count=len(model_messages),
            agent_role="agent",
        )
        try:
            response = turn_llm.invoke(model_messages)
            response = _recover_protocol_leak_sync(
                response,
                model_messages,
            )
        except Exception as exc:
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content=f"LLM invoke failed: {exc}",
                agent_role="system",
            )
            state_updates.setdefault("messages", []).append(
                AIMessage(content=f"引擎内部错误，请重试。（{exc}）")
            )
            return state_updates
        return _apply_response(response, state_updates, thread_id)

    async def async_agent_node(
        state: AgentState,
        config: RunnableConfig,
    ) -> dict:
        thread_id = config.get("configurable", {}).get(
            "thread_id",
            "system_default",
        )
        raw_messages = state["messages"]
        early_response = _early_agent_response(raw_messages, thread_id)
        if early_response is not None:
            return early_response

        turn_llm, turn_instruction, budget = _select_turn_llm(raw_messages)
        (
            final_msgs,
            discarded_msgs,
            current_summary,
            state_updates,
            summary_prompt,
            envelope,
        ) = prepare_context(
            state,
            config.get("configurable", {}).get("context_token_budget"),
            turn_instruction=turn_instruction,
            tools=_context_tools(budget),
        )
        active_summary = current_summary
        summary_latency_ms = 0.0
        if summary_prompt:
            summary_started = time.monotonic()
            try:
                summary_response = await asyncio.wait_for(
                    llm.ainvoke(
                        [HumanMessage(content=summary_prompt)],
                        config={"callbacks": []},
                    ),
                    timeout=_timeout("OMNICLAW_LLM_TIMEOUT_SECONDS", 90),
                )
                active_summary = apply_summary_response(summary_response)
            except asyncio.CancelledError:
                raise
            except Exception:
                active_summary = fallback_summary(
                    current_summary,
                    discarded_msgs,
                )
            summary_latency_ms = (time.monotonic() - summary_started) * 1000
            _archive_discarded(
                thread_id=thread_id,
                discarded_msgs=discarded_msgs,
                active_summary=active_summary,
                state_updates=state_updates,
            )

        model_messages = messages_for_llm(
            final_msgs,
            active_summary,
            turn_instruction,
        )
        if turn_llm is llm and _current_turn_tool_calls(raw_messages):
            model_messages = final_answer_messages(
                model_messages,
                budget.termination_reason or "tool_budget_exhausted",
            )
        context_usage = context_request_usage(model_messages, envelope)
        audit_logger.log_event(
            thread_id=thread_id,
            event="context_projection",
            raw_history_tokens=estimate_messages_tokens(raw_messages),
            projected_history_tokens=estimate_messages_tokens(final_msgs),
            discarded_message_count=len(discarded_msgs),
            compression_stage="collapse" if discarded_msgs else "none",
            summary_latency_ms=round(summary_latency_ms, 2),
            **context_usage,
            agent_role="system",
        )
        if not context_usage["budget_compliant"]:
            state_updates.setdefault("messages", []).append(AIMessage(content=(
                "当前请求在系统提示、工具定义和输出预留后仍超过上下文预算。"
                "请提高 /token-budget，或缩短本轮输入后重试。"
            )))
            return state_updates
        audit_logger.log_event(
            thread_id=thread_id,
            event="tool_budget",
            phase=budget.phase,
            remaining_units=budget.remaining_units,
            remaining_calls=budget.remaining_calls,
            remaining_fetches=budget.remaining_fetches,
            termination_reason=budget.termination_reason,
        )
        audit_logger.log_event(
            thread_id=thread_id,
            event="llm_input",
            message_count=len(model_messages),
            agent_role="agent",
        )
        stream_writer = config.get("_omniclaw_stream_writer")
        try:
            response = await _stream_llm_response(
                turn_llm,
                model_messages,
                stream_writer,
            )
            response = await _recover_protocol_leak_async(
                response,
                model_messages,
                stream_writer,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            audit_logger.log_event(
                thread_id=thread_id,
                event="system_action",
                content=f"Async LLM invoke failed: {exc}",
                agent_role="system",
            )
            error_message = AIMessage(content=f"引擎内部错误，请重试。（{exc}）")
            if stream_writer is not None:
                await stream_writer({"type": "message_reset"})
                await stream_writer({
                    "type": "message_delta",
                    "content": error_message.content,
                })
            state_updates.setdefault("messages", []).append(
                error_message
            )
            return state_updates
        return _apply_response(response, state_updates, thread_id)

    return ManualAgentApp(
        agent_step=agent_node,
        async_agent_step=async_agent_node,
        tool_step=tool_executor.tool_node_with_logging,
        async_tool_step=lambda state, config: tool_executor.async_tool_node_with_logging(
            state,
            config,
            timeout_seconds=_timeout("OMNICLAW_TOOL_TIMEOUT_SECONDS", 60),
        ),
        state_store=_SqliteAgentStateStore(DB_PATH),
    )
