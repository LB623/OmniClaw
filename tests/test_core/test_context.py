"""
Tests for context trimming — the sliding window context management.
"""
from langchain_core.messages import (
    SystemMessage,
    HumanMessage,
    AIMessage,
    ToolMessage,
)

from omniclaw.core.context import (
    AgentState,
    build_context_envelope,
    trim_context_messages,
    trim_context_to_token_budget,
)


def _make_human(text="hello"):
    return HumanMessage(content=text)


def _make_ai(text="ok"):
    return AIMessage(content=text)


def _make_tool(text="result", tool_call_id="tc1", name="test_tool"):
    return ToolMessage(content=text, tool_call_id=tool_call_id, name=name)


class TestTrimContextMessages:
    def test_below_trigger_returns_all(self):
        msgs = [_make_human("q1"), _make_ai("a1"), _make_human("q2"), _make_ai("a2")]
        final, discarded = trim_context_messages(msgs, trigger_turns=10, keep_turns=5)
        assert len(final) == 4
        assert len(discarded) == 0

    def test_at_trigger_but_not_above(self):
        # trigger=3, we have exactly 3 turns -> no trim
        msgs = [
            _make_human("q1"), _make_ai("a1"),
            _make_human("q2"), _make_ai("a2"),
            _make_human("q3"), _make_ai("a3"),
        ]
        final, discarded = trim_context_messages(msgs, trigger_turns=3, keep_turns=2)
        # total_turns=3, which is not < trigger_turns(3), so it trims
        # keep_turns=2, so keeps last 2 turns (4 msgs)
        assert len(final) == 4
        assert len(discarded) == 2  # first turn discarded

    def test_above_trigger_trims_oldest(self):
        # 5 turns, trigger=3, keep=2 -> trim 3 oldest, keep 2 newest
        msgs = []
        for i in range(5):
            msgs.append(_make_human(f"q{i}"))
            msgs.append(_make_ai(f"a{i}"))

        final, discarded = trim_context_messages(msgs, trigger_turns=3, keep_turns=2)
        assert len(final) == 4  # 2 turns * 2 msgs each
        assert len(discarded) == 6  # 3 turns * 2 msgs each
        # Newest messages preserved
        assert "q4" in final[-2].content
        assert "a4" in final[-1].content

    def test_preserves_system_message(self):
        sys_msg = SystemMessage(content="system prompt")
        msgs = [sys_msg]
        for i in range(6):
            msgs.extend([_make_human(f"q{i}"), _make_ai(f"a{i}")])
        final, discarded = trim_context_messages(msgs, trigger_turns=3, keep_turns=2)
        assert final[0].type == "system"
        assert final[0].content == "system prompt"

    def test_system_message_not_in_discarded(self):
        sys_msg = SystemMessage(content="system prompt")
        msgs = [sys_msg]
        for i in range(6):
            msgs.extend([_make_human(f"q{i}"), _make_ai(f"a{i}")])
        final, discarded = trim_context_messages(msgs, trigger_turns=3, keep_turns=2)
        for m in discarded:
            assert m.type != "system"

    def test_empty_messages(self):
        final, discarded = trim_context_messages([], trigger_turns=5, keep_turns=2)
        assert final == []
        assert discarded == []

    def test_only_system_message(self):
        sys_msg = SystemMessage(content="sys only")
        final, discarded = trim_context_messages([sys_msg])
        assert len(final) == 1
        assert final[0].content == "sys only"

    def test_turns_with_tool_messages(self):
        """Each turn: Human -> AI(with tool_call) -> ToolMessage"""
        msgs = []
        for i in range(5):
            msgs.append(_make_human(f"q{i}"))
            msgs.append(_make_ai(f"thinking {i}"))
            msgs.append(_make_tool(f"result {i}", tool_call_id=f"tc{i}"))

        final, discarded = trim_context_messages(msgs, trigger_turns=3, keep_turns=2)
        # 2 turns kept, each has 3 msgs
        assert len(final) == 6
        # The last human should be q4
        assert "q4" in final[-3].content

    def test_partial_turn_not_lost(self):
        """If the last message is not Human, the incomplete turn is still kept."""
        msgs = [
            _make_human("q1"), _make_ai("a1"),
            _make_human("q2"),  # incomplete turn
        ]
        final, discarded = trim_context_messages(msgs, trigger_turns=1, keep_turns=1)
        # The incomplete turn q2 should be in final
        assert any("q2" in m.content for m in final if hasattr(m, "content"))


class TestAgentState:
    def test_initial_state(self):
        state: AgentState = {
            "messages": [],
            "summary": "",
        }
        assert state["messages"] == []
        assert state["summary"] == ""

    def test_state_with_messages(self):
        msgs = [HumanMessage(content="hello")]
        state: AgentState = {
            "messages": msgs,
            "summary": "previous summary",
        }
        assert len(state["messages"]) == 1
        assert state["summary"] == "previous summary"


def test_token_budget_preserves_complete_recent_turns(monkeypatch):
    import omniclaw.core.context as context

    monkeypatch.setattr(context, "estimate_message_tokens", lambda message: 10)
    messages = []
    for index in range(4):
        messages.extend([
            HumanMessage(content=f"question {index}"),
            AIMessage(content=f"answer {index}"),
        ])

    final, discarded = trim_context_to_token_budget(
        messages,
        max_tokens=45,
        keep_recent_turns=1,
    )

    assert [message.content for message in final] == [
        "question 2",
        "answer 2",
        "question 3",
        "answer 3",
    ]
    assert len(discarded) == 4


def test_oversized_recent_turn_is_compacted_without_breaking_tool_chain(
    monkeypatch,
):
    import omniclaw.core.context as context

    def content_length_tokens(message):
        content = message.content if isinstance(message.content, str) else ""
        tool_calls = getattr(message, "tool_calls", None) or []
        return len(content) + len(str(tool_calls)) + 4

    monkeypatch.setattr(
        context,
        "estimate_message_tokens",
        content_length_tokens,
    )
    messages = [
        HumanMessage(content="问题" * 80),
        AIMessage(
            content="分析" * 80,
            tool_calls=[{
                "name": "read_office_file",
                "args": {"path": "report.txt"},
                "id": "call-1",
            }],
        ),
        ToolMessage(
            content="结果" * 160,
            tool_call_id="call-1",
            name="read_office_file",
        ),
    ]

    final, discarded = trim_context_to_token_budget(
        messages,
        max_tokens=220,
        keep_recent_turns=1,
    )

    assert discarded == []
    assert sum(content_length_tokens(message) for message in final) <= 220
    assert [message.type for message in final] == ["human", "ai", "tool"]
    assert final[1].tool_calls[0]["id"] == "call-1"
    assert final[2].tool_call_id == "call-1"
    assert any("上下文预算截断" in message.content for message in final)


def test_context_envelope_reserves_fixed_request_costs(monkeypatch):
    import omniclaw.core.context as context

    monkeypatch.setattr(
        context,
        "estimate_message_tokens",
        lambda message: len(str(message.content)),
    )
    monkeypatch.setattr(
        context,
        "estimate_tool_schema_tokens",
        lambda tools: 100,
    )

    envelope = build_context_envelope(
        model_context_window=1000,
        history_budget=800,
        system_message=SystemMessage(content="s" * 50),
        tools=[object()],
        output_reserve_tokens=100,
        safety_margin_percent=10,
    )

    assert envelope.system_tokens == 50
    assert envelope.configured_history_budget == 800
    assert envelope.tool_schema_tokens == 100
    assert envelope.output_reserve_tokens == 100
    assert envelope.safety_margin_tokens == 100
    assert envelope.history_budget == 650
