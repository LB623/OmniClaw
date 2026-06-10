"""
Tests for single-agent graph creation and structure.
"""
import os
from unittest.mock import patch, MagicMock
from langchain_core.tools import tool

from omniclaw.core.agent import create_agent_app, build_agent_tools, _validate_unique_tool_names
from omniclaw.core.context import AgentState


class TestCreateAgentApp:
    def test_returns_compiled_graph(self):
        """create_agent_app should return a compiled LangGraph app."""
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )
            assert app is not None

    def test_accepts_custom_tools(self):
        @tool
        def custom_test_tool(x: str) -> str:
            """A custom tool for testing."""
            return f"got: {x}"

        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
                tools=[custom_test_tool],
            )
            assert app is not None

    def test_custom_tools_are_actually_bound(self):
        """Custom tools must be passed to bind_tools, not silently discarded."""
        @tool
        def specialized_tool(query: str) -> str:
            """A specialized tool."""
            return f"result: {query}"

        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
                tools=[specialized_tool],
            )

            # Verify bind_tools received the custom tool
            call_args = mock_llm.bind_tools.call_args[0]
            bound_tool_names = [t.name for t in call_args[0]]
            assert "specialized_tool" in bound_tool_names
            # Default tools must also be present
            assert "execute_office_shell" in bound_tool_names
            assert "read_office_file" in bound_tool_names
            assert "calculator" in bound_tool_names

    def test_accepts_checkpointer(self):
        from langgraph.checkpoint.memory import InMemorySaver

        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            checkpointer = InMemorySaver()
            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
                checkpointer=checkpointer,
            )
            assert app is not None

    def test_graph_has_single_agent_structure(self):
        """Single-agent graph: agent + tools, no supervisor or workers."""
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )
            graph = app.get_graph()
            nodes = graph.nodes
            # Single agent + tools
            assert "agent" in nodes
            assert "tools" in nodes
            # No supervisor or worker nodes
            assert "supervisor" not in nodes
            assert "coder" not in nodes
            assert "researcher" not in nodes
            assert "general" not in nodes

    def test_graph_flows_agent_to_tools_and_end(self):
        """Agent → tools → agent loop, or agent → END."""
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )
            graph = app.get_graph()
            edges = graph.edges

            # START → agent
            start_targets = [e.target for e in edges if e.source == "__start__"]
            assert "agent" in start_targets

            # tools → agent
            tool_targets = [e.target for e in edges if e.source == "tools"]
            assert "agent" in tool_targets


class TestBuildAgentTools:
    def test_default_tools_include_all_categories(self):
        tools = build_agent_tools()
        tool_names = [t.name for t in tools]

        # File tools
        assert "execute_office_shell" in tool_names
        assert "write_office_file" in tool_names
        assert "read_office_file" in tool_names
        assert "list_office_files" in tool_names
        # Builtin tools
        assert "calculator" in tool_names
        assert "get_current_time" in tool_names
        assert "save_user_profile" in tool_names
        assert "schedule_task" in tool_names
        assert "list_scheduled_tasks" in tool_names
        assert "delete_scheduled_task" in tool_names
        assert "modify_scheduled_task" in tool_names

    def test_custom_tools_are_appended(self):
        @tool
        def my_custom_tool(x: str) -> str:
            """Custom."""
            return x

        tools = build_agent_tools(custom_tools=[my_custom_tool])
        tool_names = [t.name for t in tools]
        assert "my_custom_tool" in tool_names
        # Default tools still present
        assert "execute_office_shell" in tool_names

    def test_duplicate_tool_names_raise_error(self):
        @tool
        def execute_office_shell(x: str) -> str:
            """Duplicate name."""
            return x

        try:
            build_agent_tools(custom_tools=[execute_office_shell])
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "execute_office_shell" in str(e)
            assert "冲突" in str(e)

    def test_none_custom_tools_returns_defaults(self):
        tools1 = build_agent_tools(custom_tools=None)
        tools2 = build_agent_tools(custom_tools=[])
        assert len(tools1) == len(tools2)
        assert [t.name for t in tools1] == [t.name for t in tools2]


class TestValidateUniqueToolNames:
    def test_empty_list(self):
        assert _validate_unique_tool_names([]) == []

    def test_unique_names_pass(self):
        @tool
        def tool_a(x: str) -> str:
            """A."""
            return x

        @tool
        def tool_b(x: str) -> str:
            """B."""
            return x

        result = _validate_unique_tool_names([tool_a, tool_b])
        assert len(result) == 2

    def test_duplicate_names_raise(self):
        @tool
        def my_tool(x: str) -> str:
            """Tool."""
            return x

        try:
            _validate_unique_tool_names([my_tool, my_tool])
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "冲突" in str(e)
