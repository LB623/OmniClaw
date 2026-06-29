import asyncio
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass
from typing import Optional

from langchain_core.messages import AIMessage, RemoveMessage, messages_from_dict, messages_to_dict
from langchain_core.runnables import RunnableConfig

from ..context import AgentState


@dataclass(frozen=True)
class ManualGraphEdge:
    source: str
    target: str


@dataclass(frozen=True)
class ManualGraph:
    nodes: dict
    edges: list[ManualGraphEdge]


@dataclass(frozen=True)
class StateSnapshot:
    values: dict


class SqliteAgentStateStore:
    """Small state store replacing LangGraph checkpointing for the manual loop."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    @property
    def _state_db_path(self) -> str:
        return f"{self.db_path}.manual"

    def _connect(self):
        os.makedirs(os.path.dirname(self._state_db_path), exist_ok=True)
        conn = sqlite3.connect(self._state_db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_threads (
                thread_id TEXT PRIMARY KEY,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        return conn

    def load(self, thread_id: str) -> AgentState:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM agent_threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        if not row:
            return {"messages": [], "summary": ""}
        try:
            payload = json.loads(row[0])
            return {
                "messages": messages_from_dict(payload.get("messages", [])),
                "summary": str(payload.get("summary", "")),
            }
        except Exception:
            return {"messages": [], "summary": ""}

    def save(self, thread_id: str, state: AgentState) -> None:
        payload = json.dumps(
            {
                "messages": messages_to_dict(state.get("messages", [])),
                "summary": state.get("summary", ""),
            },
            ensure_ascii=False,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_threads(thread_id, state_json, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(thread_id) DO UPDATE SET
                    state_json = excluded.state_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (thread_id, payload),
            )


def thread_id_from_config(config: Optional[RunnableConfig]) -> str:
    if not config:
        return "system_default"
    return config.get("configurable", {}).get("thread_id", "system_default")


def merge_messages(existing: list, updates: list) -> list:
    merged = [_ensure_message_id(message) for message in existing]
    for message in updates:
        if isinstance(message, RemoveMessage):
            remove_id = message.id
            merged = [
                item
                for item in merged
                if getattr(item, "id", None) != remove_id
            ]
        else:
            merged.append(_ensure_message_id(message))
    return merged


def _ensure_message_id(message):
    if isinstance(message, RemoveMessage) or getattr(message, "id", None):
        return message
    return message.model_copy(update={"id": f"msg-{uuid.uuid4().hex}"})


def merge_state(base: AgentState, update: dict) -> AgentState:
    state = {
        "messages": list(base.get("messages", [])),
        "summary": base.get("summary", ""),
    }
    if "messages" in update:
        state["messages"] = merge_messages(state["messages"], update["messages"])
    if "summary" in update:
        state["summary"] = update["summary"]
    return state


class ManualAgentApp:
    """Hand-written agent loop with a LangGraph-compatible surface."""

    def __init__(
        self,
        *,
        agent_step,
        async_agent_step,
        tool_step,
        async_tool_step,
        state_store: Optional[SqliteAgentStateStore] = None,
    ):
        self._agent_step = agent_step
        self._async_agent_step = async_agent_step
        self._tool_step = tool_step
        self._async_tool_step = async_tool_step
        self._state_store = state_store

    def get_graph(self) -> ManualGraph:
        return ManualGraph(
            nodes={"agent": {}, "tools": {}},
            edges=[
                ManualGraphEdge("__start__", "agent"),
                ManualGraphEdge("agent", "tools"),
                ManualGraphEdge("agent", "__end__"),
                ManualGraphEdge("tools", "agent"),
            ],
        )

    def _initial_state(self, inputs: dict, config: Optional[RunnableConfig]):
        if config and self._state_store is not None:
            state = self._state_store.load(thread_id_from_config(config))
        else:
            state = {"messages": [], "summary": ""}
        return merge_state(state, inputs)

    def _persist(self, config: Optional[RunnableConfig], state: AgentState) -> None:
        if config and self._state_store is not None:
            self._state_store.save(thread_id_from_config(config), state)

    def invoke(
        self,
        inputs: dict,
        config: Optional[RunnableConfig] = None,
        **kwargs,
    ) -> AgentState:
        state = self._initial_state(inputs, config)
        limit = int((config or {}).get("recursion_limit", 30))
        for _ in range(max(1, limit)):
            agent_update = self._agent_step(state, config or {})
            state = merge_state(state, agent_update)
            self._persist(config, state)
            latest = state["messages"][-1] if state.get("messages") else None
            if not getattr(latest, "tool_calls", None):
                return state
            tool_update = self._tool_step(state, config or {})
            state = merge_state(state, tool_update)
            self._persist(config, state)
        state = merge_state(state, {
            "messages": [AIMessage(content="已达到本轮最大执行步数，任务已停止。")]
        })
        self._persist(config, state)
        return state

    async def ainvoke(
        self,
        inputs: dict,
        config: Optional[RunnableConfig] = None,
        **kwargs,
    ) -> AgentState:
        state = self._initial_state(inputs, config)
        limit = int((config or {}).get("recursion_limit", 30))
        for _ in range(max(1, limit)):
            agent_update = await self._async_agent_step(state, config or {})
            state = merge_state(state, agent_update)
            self._persist(config, state)
            latest = state["messages"][-1] if state.get("messages") else None
            if not getattr(latest, "tool_calls", None):
                return state
            tool_update = await self._async_tool_step(state, config or {})
            state = merge_state(state, tool_update)
            self._persist(config, state)
        state = merge_state(state, {
            "messages": [AIMessage(content="已达到本轮最大执行步数，任务已停止。")]
        })
        self._persist(config, state)
        return state

    async def astream(
        self,
        inputs: dict,
        config: Optional[RunnableConfig] = None,
        stream_mode: str = "updates",
        **kwargs,
    ):
        state = self._initial_state(inputs, config)
        limit = int((config or {}).get("recursion_limit", 30))
        for _ in range(max(1, limit)):
            stream_queue: asyncio.Queue = asyncio.Queue()
            step_config = dict(config or {})

            async def stream_writer(event: dict) -> None:
                await stream_queue.put(event)

            step_config["_omniclaw_stream_writer"] = stream_writer

            async def run_agent_step():
                try:
                    return await self._async_agent_step(state, step_config)
                finally:
                    await stream_queue.put(None)

            step_task = asyncio.create_task(run_agent_step())
            try:
                while True:
                    stream_event = await stream_queue.get()
                    if stream_event is None:
                        break
                    yield {"agent_stream": stream_event}
                agent_update = await step_task
            finally:
                if not step_task.done():
                    step_task.cancel()
                    await asyncio.gather(step_task, return_exceptions=True)
            state = merge_state(state, agent_update)
            self._persist(config, state)
            yield {"agent": agent_update}
            latest = state["messages"][-1] if state.get("messages") else None
            if not getattr(latest, "tool_calls", None):
                return
            tool_update = await self._async_tool_step(state, config or {})
            state = merge_state(state, tool_update)
            self._persist(config, state)
            yield {"tools": tool_update}
        final_update = {
            "messages": [AIMessage(content="已达到本轮最大执行步数，任务已停止。")]
        }
        state = merge_state(state, final_update)
        self._persist(config, state)
        yield {"agent": final_update}

    async def aget_state(self, config: RunnableConfig):
        if self._state_store is None:
            return StateSnapshot({"messages": [], "summary": ""})
        return StateSnapshot(
            self._state_store.load(thread_id_from_config(config))
        )

    async def aupdate_state(self, config: RunnableConfig, values: dict):
        if self._state_store is None:
            return
        thread_id = thread_id_from_config(config)
        state = self._state_store.load(thread_id)
        state = merge_state(state, values)
        self._state_store.save(thread_id, state)
