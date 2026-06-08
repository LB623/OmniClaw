"""
Tests for agent graph creation and structure.
"""
import os
from unittest.mock import patch, MagicMock
from langchain_core.tools import tool

from omniclaw.core.agent import create_agent_app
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

    def test_graph_has_required_nodes(self):
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )
            # The compiled graph should have agent and tools nodes
            graph = app.get_graph()
            nodes = graph.nodes
            assert "agent" in nodes
            assert "tools" in nodes
