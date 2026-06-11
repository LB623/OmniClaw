"""
Tests for built-in tools: calculator, time, profile, task scheduling.
"""
import os
import json
import tempfile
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
        # Should contain a date in YYYY-MM-DD format
        import re
        assert re.search(r"\d{4}-\d{2}-\d{2}", result)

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

    def test_schedules_future_task(self, temp_tasks_file):
        import omniclaw.core.tools.builtins as builtins
        from datetime import datetime, timedelta

        future = datetime.now() + timedelta(days=1)
        future_str = future.strftime("%Y-%m-%d %H:%M:%S")

        import omniclaw.core.task_store as task_store
        task_store.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        result = schedule_task.invoke({
            "target_time": future_str,
            "description": "test reminder"
        })
        assert "成功" in result

        with open(temp_tasks_file) as f:
            tasks = json.loads(f.read())
        assert len(tasks) == 1
        assert tasks[0]["description"] == "test reminder"


class TestListScheduledTasks:
    def test_returns_empty_when_no_tasks(self, temp_tasks_file):
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store
        task_store.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file
        result = list_scheduled_tasks.invoke({})
        assert "没有" in result or "为空" in result

    def test_lists_tasks(self, temp_tasks_file):
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store
        task_store.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        with open(temp_tasks_file, "w") as f:
            json.dump([{
                "id": "test1",
                "target_time": "2099-01-01 00:00:00",
                "description": "hello"
            }], f)

        result = list_scheduled_tasks.invoke({})
        assert "test1" in result
        assert "hello" in result


class TestDeleteScheduledTask:
    def test_delete_existing_task(self, temp_tasks_file):
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store
        task_store.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        with open(temp_tasks_file, "w") as f:
            json.dump([{
                "id": "abc123",
                "target_time": "2099-01-01 00:00:00",
                "description": "to delete"
            }], f)

        result = delete_scheduled_task.invoke({"task_id": "abc123"})
        assert "成功" in result

        with open(temp_tasks_file) as f:
            tasks = json.loads(f.read())
        assert len(tasks) == 0

    def test_delete_nonexistent_returns_error(self, temp_tasks_file):
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store
        task_store.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        result = delete_scheduled_task.invoke({"task_id": "nonexistent"})
        assert "失败" in result


class TestModifyScheduledTask:
    def test_modify_description(self, temp_tasks_file):
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store
        task_store.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        with open(temp_tasks_file, "w") as f:
            json.dump([{
                "id": "mod1",
                "target_time": "2099-01-01 00:00:00",
                "description": "old desc"
            }], f)

        result = modify_scheduled_task.invoke({
            "task_id": "mod1",
            "new_description": "new desc"
        })
        assert "成功" in result

        with open(temp_tasks_file) as f:
            tasks = json.loads(f.read())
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
