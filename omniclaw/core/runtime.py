import asyncio
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator

from langchain_core.messages import HumanMessage, RemoveMessage

_BUDGET_BLOCK_PREFIX = "[ERROR|validation|"
_BUDGET_BLOCK_REASONS = {
    "tool_call_limit_exhausted",
    "https_fetch_limit_exhausted",
    "tool_unit_budget_exhausted",
    "tool_reserve_restricted",
}


class RuntimeEventType(str, Enum):
    TURN_STARTED = "turn_started"
    MESSAGE_STARTED = "message_started"
    MESSAGE_DELTA = "message_delta"
    MESSAGE_RESET = "message_reset"
    MESSAGE_FINISHED = "message_finished"
    TOOL_STARTED = "tool_started"
    TOOL_FINISHED = "tool_finished"
    MESSAGE = "message"
    TURN_CANCELLED = "turn_cancelled"
    ERROR = "error"
    TURN_FINISHED = "turn_finished"


@dataclass(frozen=True)
class RuntimeEvent:
    type: RuntimeEventType
    data: dict[str, Any] = field(default_factory=dict)


class AgentSession:
    """封装手写 Agent 会话、事件协议、取消和失败回滚。"""

    def __init__(self, app, config: dict):
        self._app = app
        self._config = config
        self._active_task: asyncio.Task | None = None

    @property
    def is_running(self) -> bool:
        return self._active_task is not None and not self._active_task.done()

    async def cancel(self) -> bool:
        task = self._active_task
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def _existing_message_ids(self) -> set[str]:
        try:
            snapshot = await self._app.aget_state(self._config)
        except Exception:
            return set()
        return {
            message.id
            for message in snapshot.values.get("messages", [])
            if message.id
        }

    async def _rollback(self, existing_ids: set[str]) -> None:
        try:
            snapshot = await self._app.aget_state(self._config)
            removals = [
                RemoveMessage(id=message.id)
                for message in snapshot.values.get("messages", [])
                if message.id and message.id not in existing_ids
            ]
            if removals:
                await self._app.aupdate_state(
                    self._config,
                    {"messages": removals},
                )
        except Exception:
            return

    async def _produce(
        self,
        user_input: str | HumanMessage,
        queue: asyncio.Queue,
    ) -> None:
        existing_ids = await self._existing_message_ids()
        shown_message_ids: set[str] = set()
        stream_active = False
        streamed_content = ""
        input_message = (
            user_input
            if isinstance(user_input, HumanMessage)
            else HumanMessage(content=str(user_input))
        )
        await queue.put(RuntimeEvent(RuntimeEventType.TURN_STARTED))
        try:
            async for update in self._app.astream(
                {"messages": [input_message]},
                config=self._config,
                stream_mode="updates",
            ):
                for node_name, node_data in update.items():
                    if node_name == "agent_stream":
                        event_type = node_data.get("type")
                        if event_type == "message_reset":
                            streamed_content = ""
                            if stream_active:
                                await queue.put(RuntimeEvent(
                                    RuntimeEventType.MESSAGE_RESET,
                                ))
                            continue
                        if event_type != "message_delta":
                            continue
                        content = str(node_data.get("content", "") or "")
                        if not content:
                            continue
                        if not stream_active:
                            stream_active = True
                            await queue.put(RuntimeEvent(
                                RuntimeEventType.MESSAGE_STARTED,
                            ))
                        streamed_content += content
                        await queue.put(RuntimeEvent(
                            RuntimeEventType.MESSAGE_DELTA,
                            {"content": content},
                        ))
                        continue

                    messages = node_data.get("messages", [])
                    if node_name == "agent":
                        for message in messages:
                            tool_calls = getattr(message, "tool_calls", None)
                            if tool_calls:
                                if stream_active:
                                    await queue.put(RuntimeEvent(
                                        RuntimeEventType.MESSAGE_FINISHED,
                                        {
                                            "content": streamed_content,
                                            "tool_call": True,
                                        },
                                    ))
                                    stream_active = False
                                    streamed_content = ""
                                for tool_call in tool_calls:
                                    await queue.put(RuntimeEvent(
                                        RuntimeEventType.TOOL_STARTED,
                                        {
                                            "name": tool_call["name"],
                                            "arguments": tool_call["args"],
                                        },
                                    ))
                                continue

                            message_id = getattr(message, "id", None)
                            content = getattr(message, "content", None)
                            if (
                                not content
                                or (message_id and message_id in shown_message_ids)
                            ):
                                continue
                            if message_id:
                                shown_message_ids.add(message_id)
                            if stream_active:
                                await queue.put(RuntimeEvent(
                                    RuntimeEventType.MESSAGE_FINISHED,
                                    {
                                        "content": str(content),
                                        "tool_call": False,
                                    },
                                ))
                                stream_active = False
                                streamed_content = ""
                                continue
                            await queue.put(RuntimeEvent(
                                RuntimeEventType.MESSAGE,
                                {"content": str(content)},
                            ))
                    elif node_name == "tools":
                        budget_blocks: dict[tuple[str, str], int] = {}
                        for message in messages:
                            name = getattr(message, "name", None)
                            if name:
                                content = str(
                                    getattr(message, "content", "") or ""
                                )
                                reason = None
                                if content.startswith(_BUDGET_BLOCK_PREFIX):
                                    reason = content[
                                        len(_BUDGET_BLOCK_PREFIX):
                                    ].split("]", 1)[0]
                                if reason in _BUDGET_BLOCK_REASONS:
                                    key = (name, reason)
                                    budget_blocks[key] = (
                                        budget_blocks.get(key, 0) + 1
                                    )
                                    continue
                                await queue.put(RuntimeEvent(
                                    RuntimeEventType.TOOL_FINISHED,
                                    {
                                        "name": name,
                                        "success": not content.startswith(
                                            "[ERROR|"
                                        ),
                                    },
                                ))
                        for (name, reason), count in budget_blocks.items():
                            await queue.put(RuntimeEvent(
                                RuntimeEventType.TOOL_FINISHED,
                                {
                                    "name": name,
                                    "success": False,
                                    "blocked": True,
                                    "reason": reason,
                                    "count": count,
                                },
                            ))
        except asyncio.CancelledError:
            if stream_active:
                await queue.put(RuntimeEvent(
                    RuntimeEventType.MESSAGE_FINISHED,
                    {"content": streamed_content, "interrupted": True},
                ))
            await self._rollback(existing_ids)
            await queue.put(RuntimeEvent(RuntimeEventType.TURN_CANCELLED))
        except Exception as exc:
            if stream_active:
                await queue.put(RuntimeEvent(
                    RuntimeEventType.MESSAGE_FINISHED,
                    {"content": streamed_content, "interrupted": True},
                ))
            await self._rollback(existing_ids)
            await queue.put(RuntimeEvent(
                RuntimeEventType.ERROR,
                {"error": str(exc)},
            ))
        finally:
            await queue.put(RuntimeEvent(RuntimeEventType.TURN_FINISHED))
            await queue.put(None)

    async def stream(
        self,
        user_input: str | HumanMessage,
    ) -> AsyncIterator[RuntimeEvent]:
        if self.is_running:
            raise RuntimeError("当前会话已有任务正在执行。")

        queue: asyncio.Queue = asyncio.Queue()
        producer = asyncio.create_task(self._produce(user_input, queue))
        # 先让 producer 至少执行到首个 await，避免启动前取消导致来不及发送结束哨兵。
        await asyncio.sleep(0)
        self._active_task = producer
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield event
        finally:
            if not producer.done():
                producer.cancel()
                await asyncio.gather(producer, return_exceptions=True)
            if self._active_task is producer:
                self._active_task = None
