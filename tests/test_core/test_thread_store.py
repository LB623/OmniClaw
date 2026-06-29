import os

import pytest
from langchain_core.messages import HumanMessage

from omniclaw.core import thread_store
from omniclaw.core.agent import _SqliteAgentStateStore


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


def test_new_thread_id_has_empty_manual_loop_state(
    isolated_thread_store,
    tmp_path,
):
    state_store = _SqliteAgentStateStore(str(tmp_path / "state.sqlite3"))
    state_store.save(
        "existing-thread",
        {"messages": [HumanMessage(content="stored")], "summary": "old"},
    )

    new_thread_id = thread_store.create_new_thread_id()

    old_state = state_store.load("existing-thread")
    new_state = state_store.load(new_thread_id)
    assert old_state["summary"] == "old"
    assert old_state["messages"][0].content == "stored"
    assert new_state == {"messages": [], "summary": ""}
