"""
Tests for single-agent graph creation and structure.
"""
import os
from unittest.mock import patch, MagicMock
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from omniclaw.core.execution import ExecutionResult

from omniclaw.core.agent import (
    _build_system_prompt,
    _validate_unique_tool_names,
    build_agent_tools,
    create_agent_app,
)
from omniclaw.core.context import AgentState
from omniclaw.core.context import ContextEnvelope
from omniclaw.core.context_archive import ContextArchiveStore


class TestCreateAgentApp:
    def test_runtime_config_forwards_context_token_budget(self):
        with (
            patch("omniclaw.core.agent.get_provider") as mock_provider,
            patch("omniclaw.core.agent.prepare_context") as mock_prepare,
        ):
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_llm.invoke.return_value = AIMessage(content="ok")
            mock_provider.return_value = mock_llm
            mock_prepare.return_value = (
                [HumanMessage(content="hello")],
                [],
                "",
                {},
                None,
                ContextEnvelope(
                    total_budget=32000,
                    configured_history_budget=32000,
                    system_tokens=100,
                    tool_schema_tokens=100,
                    output_reserve_tokens=1024,
                    safety_margin_tokens=3200,
                    history_budget=27576,
                ),
            )
            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )

            app._agent_step(
                {"messages": [HumanMessage(content="hello")], "summary": ""},
                {"configurable": {"context_token_budget": 32000}},
            )

        mock_prepare.assert_called_once()
        assert mock_prepare.call_args.args[1] == 32000
        assert mock_prepare.call_args.kwargs["tools"]

    def test_discarded_turns_are_archived_before_removal(
        self,
        tmp_path,
        monkeypatch,
    ):
        db_path = str(tmp_path / "state.sqlite3")
        monkeypatch.setattr("omniclaw.core.agent.DB_PATH", db_path)
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_llm.invoke.side_effect = [
                AIMessage(content='{"goal":"continue"}'),
                AIMessage(content="done"),
            ]
            mock_provider.return_value = mock_llm
            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )

            result = app.invoke(
                {"messages": [
                    HumanMessage(content="q1"),
                    AIMessage(content="a1"),
                    HumanMessage(content="q2"),
                    AIMessage(content="a2"),
                    HumanMessage(content="q3"),
                ]},
                {
                    "configurable": {
                        "thread_id": "archive-test",
                        "context_token_budget": 20,
                    }
                },
            )

        assert [message.content for message in result["messages"]] == [
            "q2",
            "a2",
            "q3",
            "done",
        ]
        segments = ContextArchiveStore(db_path).list_segments("archive-test")
        assert len(segments) == 1
        assert [message.content for message in segments[0].messages] == [
            "q1",
            "a1",
        ]

    def test_returns_compiled_graph(self):
        """create_agent_app should return an executable manual agent app."""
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
        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
                checkpointer=object(),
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

    def test_agent_executes_recoverable_single_file_deletion(
        self,
        temp_workspace,
    ):
        import omniclaw.core.tools.sandbox_tools as sandbox_tools

        office = os.path.join(temp_workspace, "office")
        sandbox_tools.OFFICE_DIR = office
        target_path = os.path.join(office, "result.md")
        with open(target_path, "w", encoding="utf-8") as file:
            file.write("result")

        with patch("omniclaw.core.agent.get_provider") as mock_provider:
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_llm.invoke.side_effect = [
                AIMessage(
                    content="",
                    tool_calls=[{
                        "name": "trash_office_path",
                        "args": {"path": "result.md"},
                        "id": "trash-1",
                    }],
                ),
                AIMessage(content="`result.md` 已移入可恢复回收站。"),
            ]
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )
            state = app.invoke({
                "messages": [HumanMessage(content="删除 result.md 文件")],
                "summary": "",
            })

        tool_messages = [
            message
            for message in state["messages"]
            if isinstance(message, ToolMessage)
        ]
        assert len(tool_messages) == 1
        assert "已移入可恢复回收站" in tool_messages[0].content
        assert not os.path.exists(target_path)
        assert os.listdir(os.path.join(office, ".trash"))
        assert state["messages"][-1].content == (
            "`result.md` 已移入可恢复回收站。"
        )

    def test_agent_executes_python_file_with_dedicated_tool(
        self,
        temp_workspace,
    ):
        import omniclaw.core.tools.sandbox_tools as sandbox_tools

        office = os.path.join(temp_workspace, "office")
        sandbox_tools.OFFICE_DIR = office
        with open(
            os.path.join(office, "demo.py"),
            "w",
            encoding="utf-8",
        ) as file:
            file.write("print('hello')")

        with (
            patch("omniclaw.core.agent.get_provider") as mock_provider,
            patch(
                "omniclaw.core.tools.sandbox_tools."
                "DockerPythonExecutionBackend"
            ) as backend_type,
        ):
            backend_type.return_value.execute.return_value = ExecutionResult(
                backend="docker-python",
                returncode=0,
                stdout="hello\n",
                stderr="",
            )
            mock_llm = MagicMock()
            mock_llm.bind_tools.return_value = mock_llm
            mock_llm.invoke.side_effect = [
                AIMessage(
                    content="",
                    tool_calls=[{
                        "name": "run_python_file",
                        "args": {"filepath": "demo.py"},
                        "id": "python-1",
                    }],
                ),
                AIMessage(content="脚本真实输出：hello"),
            ]
            mock_provider.return_value = mock_llm

            app = create_agent_app(
                provider_name="openai",
                model_name="gpt-4o-mini",
            )
            state = app.invoke({
                "messages": [HumanMessage(content="执行 demo.py")],
                "summary": "",
            })

        tool_messages = [
            message
            for message in state["messages"]
            if isinstance(message, ToolMessage)
        ]
        assert len(tool_messages) == 1
        assert "[STDOUT]\nhello" in tool_messages[0].content
        assert state["messages"][-1].content == "脚本真实输出：hello"


class TestBuildAgentTools:
    def test_default_tools_include_all_categories(self):
        tools = build_agent_tools()
        tool_names = [t.name for t in tools]

        # File tools
        assert "execute_office_shell" in tool_names
        assert "write_office_file" in tool_names
        assert "trash_office_path" in tool_names
        assert "run_python_file" in tool_names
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


class TestBuildSystemPrompt:
    def test_uses_generic_progressive_skill_disclosure(self):
        zh_prompt = _build_system_prompt(
            profile="",
            summary="",
            lang="zh",
        )
        en_prompt = _build_system_prompt(
            profile="",
            summary="",
            lang="en",
        )

        assert "【Skill 渐进式披露规则】" in zh_prompt
        assert "首次使用必须先调用该 Skill 的 help 模式" in zh_prompt
        assert "【Progressive Skill Disclosure】" in en_prompt
        assert "call that Skill in help mode before its first use" in en_prompt
        assert "aihot" not in zh_prompt.lower()
        assert "aihot" not in en_prompt.lower()

    def test_places_profile_before_context_summary(self):
        prompt = _build_system_prompt(
            profile="用户偏好",
            summary="当前任务",
            lang="zh",
        )

        assert prompt.index("【用户画像】") < prompt.index("【上下文摘要】")
        assert prompt.index("用户偏好") < prompt.index("当前任务")

    def test_uses_environment_language_for_headers(
        self,
        monkeypatch,
    ):
        monkeypatch.setenv("OMNICLAW_LANG", "en")

        prompt = _build_system_prompt(
            profile="Profile",
            summary="Summary",
        )

        assert "【User Profile】" in prompt
        assert "【Context Summary】" in prompt
        assert "【用户画像】" not in prompt
        assert "【上下文摘要】" not in prompt

    def test_skips_empty_profile_sentinels(self):
        for profile in ("暂无记录", "No profile yet"):
            prompt = _build_system_prompt(
                profile=profile,
                summary="当前任务",
                lang="zh",
            )

            assert "【用户画像】" not in prompt
            assert "【上下文摘要】" in prompt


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
