import asyncio

from langchain_core.messages import AIMessage, ToolMessage

from omniclaw.core.runtime import AgentSession, RuntimeEventType


class _Snapshot:
    def __init__(self, messages=None):
        self.values = {"messages": messages or []}


class _FakeApp:
    def __init__(self):
        self.updated = []

    async def aget_state(self, config):
        return _Snapshot()

    async def aupdate_state(self, config, values):
        self.updated.append(values)

    async def astream(self, inputs, config, stream_mode):
        yield {"agent": {"messages": [AIMessage(
            content="",
            tool_calls=[{
                "name": "calculator",
                "args": {"expression": "1+1"},
                "id": "call-1",
            }],
        )]}}
        yield {"tools": {"messages": [ToolMessage(
            content="表达式结果是 2",
            tool_call_id="call-1",
            name="calculator",
        )]}}
        yield {"agent": {"messages": [AIMessage(content="2", id="answer")]}}


def test_agent_session_emits_typed_events():
    async def run():
        session = AgentSession(
            _FakeApp(),
            {"configurable": {"thread_id": "test"}},
        )
        return [event async for event in session.stream("1+1")]

    events = asyncio.run(run())
    event_types = [event.type for event in events]
    assert RuntimeEventType.TURN_STARTED in event_types
    assert RuntimeEventType.TOOL_STARTED in event_types
    assert RuntimeEventType.TOOL_FINISHED in event_types
    assert RuntimeEventType.MESSAGE in event_types
    assert event_types[-1] == RuntimeEventType.TURN_FINISHED
    finished = next(
        event
        for event in events
        if event.type == RuntimeEventType.TOOL_FINISHED
    )
    assert finished.data == {"name": "calculator", "success": True}


def test_agent_session_emits_deltas_before_finished_without_duplicate_message():
    class StreamingApp(_FakeApp):
        async def astream(self, inputs, config, stream_mode):
            yield {"agent_stream": {
                "type": "message_delta",
                "content": "你",
            }}
            yield {"agent_stream": {
                "type": "message_delta",
                "content": "好",
            }}
            yield {"agent": {
                "messages": [AIMessage(content="你好", id="answer")],
            }}

    async def run():
        session = AgentSession(StreamingApp(), {})
        return [event async for event in session.stream("hello")]

    events = asyncio.run(run())
    assert [event.type for event in events] == [
        RuntimeEventType.TURN_STARTED,
        RuntimeEventType.MESSAGE_STARTED,
        RuntimeEventType.MESSAGE_DELTA,
        RuntimeEventType.MESSAGE_DELTA,
        RuntimeEventType.MESSAGE_FINISHED,
        RuntimeEventType.TURN_FINISHED,
    ]
    assert "".join(
        event.data["content"]
        for event in events
        if event.type == RuntimeEventType.MESSAGE_DELTA
    ) == "你好"
    assert RuntimeEventType.MESSAGE not in {event.type for event in events}


def test_agent_session_resets_protocol_leak_stream():
    class ResettingApp(_FakeApp):
        async def astream(self, inputs, config, stream_mode):
            yield {"agent_stream": {
                "type": "message_delta",
                "content": "<tool_call>",
            }}
            yield {"agent_stream": {"type": "message_reset"}}
            yield {"agent_stream": {
                "type": "message_delta",
                "content": "已恢复",
            }}
            yield {"agent": {
                "messages": [AIMessage(content="已恢复", id="answer")],
            }}

    async def run():
        session = AgentSession(ResettingApp(), {})
        return [event async for event in session.stream("hello")]

    events = asyncio.run(run())
    assert RuntimeEventType.MESSAGE_RESET in {event.type for event in events}
    finished = next(
        event
        for event in events
        if event.type == RuntimeEventType.MESSAGE_FINISHED
    )
    assert finished.data["content"] == "已恢复"


def test_agent_session_finishes_stream_before_tool_event():
    class StreamingToolApp(_FakeApp):
        async def astream(self, inputs, config, stream_mode):
            yield {"agent_stream": {
                "type": "message_delta",
                "content": "我先计算。",
            }}
            yield {"agent": {"messages": [AIMessage(
                content="我先计算。",
                tool_calls=[{
                    "name": "calculator",
                    "args": {"expression": "1+1"},
                    "id": "call-1",
                }],
            )]}}

    async def run():
        session = AgentSession(StreamingToolApp(), {})
        return [event async for event in session.stream("1+1")]

    events = asyncio.run(run())
    event_types = [event.type for event in events]
    assert event_types.index(RuntimeEventType.MESSAGE_FINISHED) < event_types.index(
        RuntimeEventType.TOOL_STARTED
    )
    finished = next(
        event
        for event in events
        if event.type == RuntimeEventType.MESSAGE_FINISHED
    )
    assert finished.data["tool_call"] is True


def test_agent_session_marks_failed_tool_result():
    class FailedToolApp(_FakeApp):
        async def astream(self, inputs, config, stream_mode):
            yield {"tools": {"messages": [ToolMessage(
                content="[ERROR|permission] denied",
                tool_call_id="call-1",
                name="execute_office_shell",
            )]}}

    async def run():
        session = AgentSession(FailedToolApp(), {})
        return [event async for event in session.stream("run")]

    events = asyncio.run(run())
    finished = next(
        event
        for event in events
        if event.type == RuntimeEventType.TOOL_FINISHED
    )
    assert finished.data == {
        "name": "execute_office_shell",
        "success": False,
    }


def test_agent_session_groups_budget_blocked_results():
    class BudgetBlockedApp(_FakeApp):
        async def astream(self, inputs, config, stream_mode):
            yield {"tools": {"messages": [
                ToolMessage(
                    content=(
                        "[ERROR|validation|tool_reserve_restricted] blocked"
                    ),
                    tool_call_id=f"call-{index}",
                    name="fetch_https_text",
                )
                for index in range(4)
            ]}}

    async def run():
        session = AgentSession(BudgetBlockedApp(), {})
        return [event async for event in session.stream("news")]

    events = asyncio.run(run())
    finished = [
        event
        for event in events
        if event.type == RuntimeEventType.TOOL_FINISHED
    ]

    assert len(finished) == 1
    assert finished[0].data == {
        "name": "fetch_https_text",
        "success": False,
        "blocked": True,
        "reason": "tool_reserve_restricted",
        "count": 4,
    }


def test_agent_session_cancel_without_active_turn_returns_false():
    async def run():
        session = AgentSession(_FakeApp(), {})
        return await session.cancel()

    assert asyncio.run(run()) is False


def test_agent_session_cancel_emits_cancelled_event():
    class BlockingApp(_FakeApp):
        async def astream(self, inputs, config, stream_mode):
            await asyncio.Event().wait()
            yield {}

    async def run():
        session = AgentSession(BlockingApp(), {})

        async def collect():
            return [event async for event in session.stream("wait")]

        collector = asyncio.create_task(collect())
        while not session.is_running:
            await asyncio.sleep(0)
        assert await session.cancel() is True
        return await collector

    events = asyncio.run(run())
    assert RuntimeEventType.TURN_CANCELLED in {
        event.type for event in events
    }
