import asyncio

from langchain_core.messages import AIMessage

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
        yield {"tools": {"messages": []}}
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
    assert RuntimeEventType.MESSAGE in event_types
    assert event_types[-1] == RuntimeEventType.TURN_FINISHED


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
