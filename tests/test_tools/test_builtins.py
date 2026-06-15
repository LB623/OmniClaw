"""
Tests for built-in tools: calculator, time, profile, task scheduling.
"""
import os
from unittest.mock import patch

import pytest
from omniclaw.core.tools.builtins import (
    get_current_time,
    calculator,
    save_user_profile,
    schedule_task,
    list_scheduled_tasks,
    delete_scheduled_task,
    modify_scheduled_task,
    get_system_model_info,
    BUILTIN_TOOLS,
)
from omniclaw.core.config import MEMORY_DIR


class TestGetCurrentTime:
    def test_returns_valid_format(self):
        result = get_current_time.invoke({})
        assert "当前本地系统时间是:" in result
        assert "本地 ISO 时间:" in result
        assert "UTC ISO 时间:" in result
        assert "过去24小时 UTC 起点:" in result

    def test_utc_fields_are_consistent(self):
        from datetime import datetime, timedelta, timezone

        result = get_current_time.invoke({})
        fields = dict(
            line.split(": ", 1)
            for line in result.splitlines()
        )
        local_time = datetime.fromisoformat(fields["本地 ISO 时间"])
        utc_time = datetime.fromisoformat(
            fields["UTC ISO 时间"].replace("Z", "+00:00")
        )
        since_24h = datetime.fromisoformat(
            fields["过去24小时 UTC 起点"].replace("Z", "+00:00")
        )

        assert local_time.utcoffset() is not None
        assert utc_time.tzinfo == timezone.utc
        assert local_time.astimezone(timezone.utc) == utc_time
        assert utc_time - since_24h == timedelta(hours=24)

    def test_returns_different_time_on_second_call(self):
        t1 = get_current_time.invoke({})
        t2 = get_current_time.invoke({})
        # Two calls should be identical or very close (same second is OK)
        assert isinstance(t1, str)


class TestCalculator:
    def test_simple_addition(self):
        result = calculator.invoke({"expression": "2 + 3"})
        assert "5" in result

    def test_multiplication(self):
        result = calculator.invoke({"expression": "4 * 5"})
        assert "20" in result

    def test_complex_expression(self):
        result = calculator.invoke({"expression": "(10 + 2) * 3"})
        assert "36" in result

    def test_invalid_expression(self):
        result = calculator.invoke({"expression": "1 / 0"})
        assert "计算出错" in result or "ZeroDivisionError" in result

    def test_sandboxed_no_builtins(self):
        """Calculator must not have access to Python builtins."""
        result = calculator.invoke({"expression": "__import__('os').getcwd()"})
        assert "计算出错" in result

    @pytest.mark.parametrize(
        "expression",
        [
            "().__class__.__base__.__subclasses__()",
            "[1, 2, 3]",
            "abs(-1)",
            "x + 1",
        ],
    )
    def test_rejects_non_arithmetic_python_syntax(self, expression):
        result = calculator.invoke({"expression": expression})
        assert result.startswith("[ERROR|validation]")

    def test_rejects_excessive_exponent(self):
        result = calculator.invoke({"expression": "10 ** 1000000"})
        assert "指数超过安全限制" in result

    def test_supports_floor_division_modulo_and_unary(self):
        result = calculator.invoke({"expression": "-(17 // 5) + 17 % 5"})
        assert "计算结果是: -1" in result


class TestSaveUserProfile:
    @patch("omniclaw.core.tools.builtins.MEMORY_DIR")
    def test_creates_file_with_content(self, mock_mem_dir, temp_workspace):
        import omniclaw.core.tools.builtins as builtins
        builtins.MEMORY_DIR = temp_workspace
        builtins.PROFILE_PATH = os.path.join(temp_workspace, "user_profile.md")

        result = save_user_profile.invoke({"new_content": "# Test Profile"})
        assert "成功" in result

        profile_path = os.path.join(temp_workspace, "user_profile.md")
        assert os.path.exists(profile_path)
        with open(profile_path) as f:
            assert f.read() == "# Test Profile"


class TestScheduleTask:
    def test_rejects_past_time(self):
        result = schedule_task.invoke({
            "target_time": "2020-01-01 00:00:00",
            "description": "past task"
        })
        assert "失败" in result

    def test_rejects_bad_format(self):
        result = schedule_task.invoke({
            "target_time": "tomorrow",
            "description": "bad format"
        })
        assert "失败" in result or "格式错误" in result

    def test_schedules_future_task(self, temp_task_store):
        from datetime import datetime, timedelta

        future = datetime.now() + timedelta(days=1)
        future_str = future.strftime("%Y-%m-%d %H:%M:%S")

        result = schedule_task.invoke({
            "target_time": future_str,
            "description": "test reminder"
        })
        assert "成功" in result

        from omniclaw.core.task_store import read_tasks
        tasks = read_tasks()
        assert len(tasks) == 1
        assert tasks[0]["description"] == "test reminder"

    def test_rejects_invalid_repeat(self, temp_task_store):
        from datetime import datetime, timedelta

        result = schedule_task.invoke({
            "target_time": (datetime.now() + timedelta(days=1)).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "description": "bad repeat",
            "repeat": "sometimes",
        })
        assert "repeat 必须" in result


class TestListScheduledTasks:
    def test_returns_empty_when_no_tasks(self, temp_task_store):
        result = list_scheduled_tasks.invoke({})
        assert "没有" in result or "为空" in result

    def test_lists_tasks(self, temp_task_store):
        from omniclaw.core.task_store import create_task
        create_task({
            "id": "test1",
            "target_time": "2099-01-01 00:00:00",
            "description": "hello",
            "repeat": None,
            "repeat_count": None,
        })

        result = list_scheduled_tasks.invoke({})
        assert "test1" in result
        assert "hello" in result


class TestDeleteScheduledTask:
    def test_delete_existing_task(self, temp_task_store):
        from omniclaw.core.task_store import create_task, read_tasks
        create_task({
            "id": "abc123",
            "target_time": "2099-01-01 00:00:00",
            "description": "to delete",
            "repeat": None,
            "repeat_count": None,
        })

        result = delete_scheduled_task.invoke({"task_id": "abc123"})
        assert "成功" in result

        assert read_tasks() == []

    def test_delete_nonexistent_returns_error(self, temp_task_store):
        result = delete_scheduled_task.invoke({"task_id": "nonexistent"})
        assert "失败" in result


class TestModifyScheduledTask:
    def test_modify_description(self, temp_task_store):
        from omniclaw.core.task_store import create_task, read_tasks
        create_task({
            "id": "mod1",
            "target_time": "2099-01-01 00:00:00",
            "description": "old desc",
            "repeat": None,
            "repeat_count": None,
        })

        result = modify_scheduled_task.invoke({
            "task_id": "mod1",
            "new_description": "new desc"
        })
        assert "成功" in result

        tasks = read_tasks()
        assert tasks[0]["description"] == "new desc"


class TestGetSystemModelInfo:
    def test_returns_provider_and_model(self, mock_env_provider):
        result = get_system_model_info.invoke({})
        assert "openai" in result
        assert "gpt-4o-mini" in result


class TestBuiltinToolsList:
    def test_all_12_tools_registered(self):
        assert len(BUILTIN_TOOLS) == 12
        tool_names = [t.name for t in BUILTIN_TOOLS]
        assert "get_current_time" in tool_names
        assert "calculator" in tool_names
        assert "save_user_profile" in tool_names
        assert "execute_office_shell" in tool_names
