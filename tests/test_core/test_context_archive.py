import sqlite3

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from omniclaw.core.agent_runtime.manual_runtime import merge_state
from omniclaw.core.context_archive import ContextArchiveStore


def test_context_archive_round_trip_and_deduplicates(tmp_path):
    store = ContextArchiveStore(str(tmp_path / "state.sqlite3"))
    messages = [
        HumanMessage(content="question", id="human-1"),
        AIMessage(content="answer", id="ai-1"),
    ]

    first_id = store.archive_messages(
        thread_id="thread-1",
        messages=messages,
        summary='{"goal":"test"}',
    )
    second_id = store.archive_messages(
        thread_id="thread-1",
        messages=messages,
        summary='{"goal":"test"}',
    )

    assert first_id == second_id
    segments = store.list_segments("thread-1")
    assert len(segments) == 1
    assert [message.content for message in segments[0].messages] == [
        "question",
        "answer",
    ]
    assert segments[0].message_count == 2
    assert len(segments[0].content_sha256) == 64


def test_merge_state_assigns_stable_message_ids():
    state = merge_state(
        {"messages": [], "summary": ""},
        {"messages": [HumanMessage(content="hello")]},
    )

    message_id = state["messages"][0].id
    assert message_id.startswith("msg-")

    merged_again = merge_state(state, {"messages": []})
    assert merged_again["messages"][0].id == message_id


def test_context_archive_detects_tampering(tmp_path):
    store = ContextArchiveStore(str(tmp_path / "state.sqlite3"))
    segment_id = store.archive_messages(
        thread_id="thread-1",
        messages=[HumanMessage(content="original", id="human-1")],
        summary="summary",
    )
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE context_archive_segments SET messages_json = ? "
            "WHERE segment_id = ?",
            ("[]", segment_id),
        )

    with pytest.raises(ValueError, match="完整性校验失败"):
        store.load_segment(segment_id)
