import asyncio
import os
from typing import TypedDict

import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph

from omniclaw.core import thread_store


class _CheckpointState(TypedDict):
    value: str


@pytest.fixture
def isolated_thread_store(tmp_path, monkeypatch):
    current_thread_path = tmp_path / "current_thread_id"
    monkeypatch.setattr(
        thread_store,
        "CURRENT_THREAD_PATH",
        str(current_thread_path),
    )
    return current_thread_path


def test_load_current_thread_id_uses_default_without_pointer(
    isolated_thread_store,
):
    assert thread_store.load_current_thread_id("configured-thread") == (
        "configured-thread"
    )


def test_create_new_thread_id_is_unique_and_persistent(
    isolated_thread_store,
):
    first_thread_id = thread_store.create_new_thread_id()
    second_thread_id = thread_store.create_new_thread_id()

    assert first_thread_id != second_thread_id
    assert second_thread_id.startswith("omniclaw_")
    assert thread_store.load_current_thread_id("fallback") == second_thread_id
    assert isolated_thread_store.read_text(encoding="utf-8") == second_thread_id


def test_save_current_thread_id_rejects_unsafe_value(
    isolated_thread_store,
):
    with pytest.raises(ValueError):
        thread_store.save_current_thread_id("../outside")

    assert not os.path.exists(isolated_thread_store)


def test_new_thread_id_has_empty_checkpoint_state(
    isolated_thread_store,
    tmp_path,
):
    async def run():
        database_path = tmp_path / "state.sqlite3"
        async with AsyncSqliteSaver.from_conn_string(
            str(database_path)
        ) as checkpointer:
            builder = StateGraph(_CheckpointState)
            builder.add_node("save", lambda state: {"value": state["value"]})
            builder.add_edge(START, "save")
            builder.add_edge("save", END)
            graph = builder.compile(checkpointer=checkpointer)

            old_config = {
                "configurable": {"thread_id": "existing-thread"}
            }
            await graph.ainvoke({"value": "stored"}, old_config)

            new_thread_id = thread_store.create_new_thread_id()
            new_config = {
                "configurable": {"thread_id": new_thread_id}
            }

            old_state = await graph.aget_state(old_config)
            new_state = await graph.aget_state(new_config)
            assert old_state.values == {"value": "stored"}
            assert new_state.values == {}

    asyncio.run(run())
