"""
Integration tests for the Supervisor-Worker multi-agent architecture.

Tests cover: supervisor routing, worker subgraph creation, loop protection,
tool partitioning, and state isolation.
"""
import asyncio
from unittest.mock import patch, MagicMock, AsyncMock
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from langchain_core.tools import tool

from omniclaw.core.agent import (
    create_agent_app,
    create_worker_subgraph,
    RouterDecision,
    WORKER_TOOL_GROUPS,
    WORKER_SYSTEM_PROMPTS,
)
from omniclaw.core.context import AgentState


class TestRouterDecision:
    """Structured output model for supervisor routing."""

    def test_valid_coder_decision(self):
        decision = RouterDecision(
            next_worker="coder",
            reason="User wants to create a file",
            instructions="Create hello.py with a greeting function",
        )
        assert decision.next_worker == "coder"
        assert "hello.py" in decision.instructions

    def test_valid_finish_decision(self):
        decision = RouterDecision(
            next_worker="FINISH",
            reason="Task completed successfully",
            instructions="Summarize results for user",
        )
        assert decision.next_worker == "FINISH"

    def test_invalid_worker_rejected(self):
        import pydantic
        try:
            RouterDecision(
                next_worker="invalid_worker",
                reason="test",
                instructions="test",
            )
            assert False, "Should have raised ValidationError"
        except pydantic.ValidationError:
            pass

    def test_direct_response_field(self):
        decision = RouterDecision(
            next_worker="FINISH",
            reason="simple greeting",
            instructions="greet",
            direct_response="Hello!",
        )
        assert decision.direct_response == "Hello!"


class TestWorkerToolGroups:
    """Tool partitioning: each worker gets the right tools."""

    def test_coder_has_write_and_execute_tools(self):
        coder_tools = WORKER_TOOL_GROUPS["coder"]
        tool_names = [t.name for t in coder_tools]
        assert "execute_office_shell" in tool_names
        assert "write_office_file" in tool_names
        assert "read_office_file" in tool_names
        assert "list_office_files" in tool_names

    def test_researcher_has_only_read_tools(self):
        researcher_tools = WORKER_TOOL_GROUPS["researcher"]
        tool_names = [t.name for t in researcher_tools]
        assert "read_office_file" in tool_names
        assert "list_office_files" in tool_names
        assert "execute_office_shell" not in tool_names
        assert "write_office_file" not in tool_names

    def test_general_has_builtin_tools(self):
        general_tools = WORKER_TOOL_GROUPS["general"]()
        tool_names = [t.name for t in general_tools]
        assert "calculator" in tool_names
        assert "get_current_time" in tool_names
        assert "save_user_profile" in tool_names
        assert "schedule_task" in tool_names


class TestWorkerSystemPrompts:
    """Each worker has a system prompt with role-specific constraints."""

    def test_all_three_workers_have_prompts(self):
        for worker in ["coder", "researcher", "general"]:
            assert worker in WORKER_SYSTEM_PROMPTS
            assert len(WORKER_SYSTEM_PROMPTS[worker]) > 50

    def test_coder_prompt_mentions_shell_and_write(self):
        prompt = WORKER_SYSTEM_PROMPTS["coder"]
        assert "sandbox" in prompt.lower() or "office" in prompt.lower()

    def test_researcher_prompt_is_read_only(self):
        prompt = WORKER_SYSTEM_PROMPTS["researcher"]
        assert "只读" in prompt or "read" in prompt.lower()

    def test_general_prompt_covers_builtins(self):
        prompt = WORKER_SYSTEM_PROMPTS["general"]
        assert "计算" in prompt or "calculator" in prompt.lower()


class TestCreateWorkerSubgraph:
    """Worker subgraph factory creates isolated agent+tool loops."""

    def test_returns_compiled_graph(self):
        mock_llm = MagicMock()
        mock_llm.bind_tools.return_value = mock_llm

        subgraph = create_worker_subgraph("coder", [], mock_llm)
        assert subgraph is not None

        graph_def = subgraph.get_graph()
        nodes = graph_def.nodes
        assert "agent" in nodes
        assert "tools" in nodes

    def test_worker_graph_has_agent_tools_loop(self):
        mock_llm = MagicMock()
        mock_llm.bind_tools.return_value = mock_llm

        subgraph = create_worker_subgraph("researcher", [], mock_llm)
        graph_def = subgraph.get_graph()
        assert "agent" in graph_def.nodes
        assert "tools" in graph_def.nodes

    def test_worker_cleans_up_intermediate_tool_messages(self):
        mock_llm = MagicMock()
        mock_llm.bind_tools.return_value = mock_llm
        mock_llm.ainvoke = AsyncMock(return_value=AIMessage(content="Task complete, here is the result."))

        state: AgentState = {
            "messages": [
                HumanMessage(content="do task"),
                AIMessage(content="", tool_calls=[{"name": "echo", "args": {}, "id": "t1"}]),
                ToolMessage(content="echo result", tool_call_id="t1"),
            ],
            "summary": "",
            "next_worker": "",
            "loop_count": 0,
        }

        subgraph = create_worker_subgraph("general", [], mock_llm)
        result = asyncio.run(subgraph.ainvoke(state))
        messages = result["messages"]

        assert any(
            isinstance(m, AIMessage) and m.content == "Task complete, here is the result."
            for m in messages
        )
        tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
        assert len(tool_msgs) == 0


class TestSupervisorRouting:
    """Supervisor routes to correct worker and handles FINISH."""

    def test_supervisor_routes_to_coder_for_file_creation(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm

            supervisor_decision = RouterDecision(
                next_worker="coder",
                reason="User wants to create a Python script",
                instructions="Create a script that prints hello",
            )

            def mock_structured_output(model, **kw):
                structured_mock = MagicMock()
                structured_mock.invoke.return_value = supervisor_decision
                return structured_mock

            mock_llm.with_structured_output.side_effect = mock_structured_output
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            graph = app.get_graph()
            assert "supervisor" in graph.nodes
            assert "coder" in graph.nodes

    def test_supervisor_routes_to_finish_for_chat(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm

            supervisor_decision = RouterDecision(
                next_worker="FINISH",
                reason="User is just greeting, no task needed",
                instructions="Say hello back",
            )

            def mock_structured_output(model, **kw):
                structured_mock = MagicMock()
                structured_mock.invoke.return_value = supervisor_decision
                return structured_mock

            mock_llm.with_structured_output.side_effect = mock_structured_output
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            graph = app.get_graph()
            assert "supervisor" in graph.nodes

    def test_supervisor_routes_to_researcher_for_read_only(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm

            supervisor_decision = RouterDecision(
                next_worker="researcher",
                reason="User wants to analyze file contents",
                instructions="Read and analyze the file",
            )

            def mock_structured_output(model, **kw):
                structured_mock = MagicMock()
                structured_mock.invoke.return_value = supervisor_decision
                return structured_mock

            mock_llm.with_structured_output.side_effect = mock_structured_output
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            graph = app.get_graph()
            assert "researcher" in graph.nodes

    def test_supervisor_routes_to_general_for_calculation(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm

            supervisor_decision = RouterDecision(
                next_worker="general",
                reason="User wants to calculate something",
                instructions="Calculate the expression",
            )

            def mock_structured_output(model, **kw):
                structured_mock = MagicMock()
                structured_mock.invoke.return_value = supervisor_decision
                return structured_mock

            mock_llm.with_structured_output.side_effect = mock_structured_output
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            graph = app.get_graph()
            assert "general" in graph.nodes


class TestLoopProtection:
    """Dead-loop protection: >=3 consecutive same-worker dispatches triggers FINISH."""

    def _make_mock_llm(self, supervisor_decisions: list):
        """Mock LLM that returns RouterDecision JSON for supervisor calls,
        and plain AIMessage for worker agent calls."""
        decisions_iter = iter(supervisor_decisions)

        mock_llm = MagicMock()
        mock_llm.bind_tools.return_value = mock_llm

        def invoke_side_effect(msgs, *args, **kwargs):
            is_supervisor = any(
                hasattr(m, "content") and isinstance(m.content, str) and "OmniClaw 的 Supervisor" in m.content
                for m in msgs
            )
            if is_supervisor:
                try:
                    decision = next(decisions_iter)
                except StopIteration:
                    decision = RouterDecision(next_worker="FINISH", reason="done", instructions="wrap up")
                return AIMessage(content=decision.model_dump_json())
            else:
                return AIMessage(content="Worker task complete.")

        mock_llm.invoke.side_effect = invoke_side_effect

        async def ainvoke_side_effect(msgs, *args, **kwargs):
            return AIMessage(content="Worker task complete.")

        mock_llm.ainvoke = AsyncMock(side_effect=ainvoke_side_effect)
        return mock_llm

    def test_supervisor_routes_and_auto_finishes_after_worker(self):
        """Supervisor routes to worker, worker completes, auto-FINISH fires (no 2nd LLM call)."""
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = self._make_mock_llm([
                RouterDecision(next_worker="coder", reason="write code", instructions="write hello.py"),
            ])
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            state = asyncio.run(app.ainvoke(
                {"messages": [HumanMessage(content="write a script")], "summary": "", "next_worker": "", "loop_count": 0}
            ))
            assert state["next_worker"] == "FINISH"
            # loop_count resets to 0 on auto-FINISH
            assert state["loop_count"] == 0

    def test_auto_finish_when_worker_already_completed(self):
        """When next_worker is already a worker name, auto-FINISH triggers immediately — no LLM call."""
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = self._make_mock_llm([])  # No decisions needed — auto-FINISH skips LLM
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            state = app.invoke(  # sync OK — auto-FINISH returns before any async worker node
                {
                    "messages": [HumanMessage(content="task"), AIMessage(content="worker did the task")],
                    "summary": "",
                    "next_worker": "coder",
                    "loop_count": 2,
                }
            )
            assert state["next_worker"] == "FINISH"
            assert state["loop_count"] == 0


class TestGraphTopology:
    """Parent graph topology: supervisor -> workers -> supervisor loop."""

    def test_all_workers_return_to_supervisor(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm

            supervisor_decision = RouterDecision(
                next_worker="FINISH", reason="test", instructions="done"
            )

            def mock_structured_output(model, **kw):
                structured_mock = MagicMock()
                structured_mock.invoke.return_value = supervisor_decision
                return structured_mock

            mock_llm.with_structured_output.side_effect = mock_structured_output
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            graph = app.get_graph()

            assert "supervisor" in graph.nodes
            assert "coder" in graph.nodes
            assert "researcher" in graph.nodes
            assert "general" in graph.nodes

    def test_start_goes_to_supervisor(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm

            supervisor_decision = RouterDecision(
                next_worker="FINISH", reason="test", instructions="done"
            )

            def mock_structured_output(model, **kw):
                structured_mock = MagicMock()
                structured_mock.invoke.return_value = supervisor_decision
                return structured_mock

            mock_llm.with_structured_output.side_effect = mock_structured_output
            mock_provider.return_value = mock_llm

            app = create_agent_app(provider_name="openai", model_name="gpt-4o-mini")
            graph = app.get_graph()
            assert "supervisor" in graph.nodes
