"""
Tests for heartbeat pacemaker — scheduled task triggering and rescheduling.
"""
import os
import json
import asyncio
from datetime import datetime, timedelta
from unittest.mock import patch, AsyncMock

import pytest
from omniclaw.core.heartbeat import pacemaker_loop


def _make_tasks_file(path, tasks):
    with open(path, "w") as f:
        json.dump(tasks, f)


@patch("omniclaw.core.heartbeat.asyncio.sleep", new_callable=AsyncMock)
class TestPacemakerLoop:
    def test_no_tasks_file_no_error(self, mock_sleep, temp_workspace):
        """Should not crash when no tasks file exists."""
        import omniclaw.core.heartbeat as hb
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store

        nonexistent = os.path.join(temp_workspace, "nonexistent.json")
        task_store.TASKS_FILE = nonexistent
        hb.TASKS_FILE = nonexistent
        builtins.TASKS_FILE = nonexistent

        mock_sleep.side_effect = [None, KeyboardInterrupt()]

        async def run():
            queue = asyncio.Queue()
            try:
                await pacemaker_loop(queue, check_interval=0.01)
            except KeyboardInterrupt:
                pass
            assert queue.empty()

        asyncio.run(run())

    def test_future_task_not_triggered(self, mock_sleep, temp_tasks_file):
        """Tasks set in the far future should not be triggered."""
        import omniclaw.core.heartbeat as hb
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store

        task_store.TASKS_FILE = temp_tasks_file
        hb.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        future = datetime.now() + timedelta(days=365)
        _make_tasks_file(temp_tasks_file, [{
            "id": "future1",
            "target_time": future.strftime("%Y-%m-%d %H:%M:%S"),
            "description": "far future task"
        }])

        mock_sleep.side_effect = [None, KeyboardInterrupt()]

        async def run():
            queue = asyncio.Queue()
            try:
                await pacemaker_loop(queue, check_interval=0.01)
            except KeyboardInterrupt:
                pass
            assert queue.empty()

        asyncio.run(run())

    def test_due_task_is_triggered(self, mock_sleep, temp_tasks_file):
        """Past-due tasks should be triggered and queued."""
        import omniclaw.core.heartbeat as hb
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store

        task_store.TASKS_FILE = temp_tasks_file
        hb.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        past = datetime.now() - timedelta(hours=1)
        _make_tasks_file(temp_tasks_file, [{
            "id": "due1",
            "target_time": past.strftime("%Y-%m-%d %H:%M:%S"),
            "description": "overdue task",
            "repeat": None,
            "repeat_count": None
        }])

        mock_sleep.side_effect = [None, KeyboardInterrupt()]

        async def run():
            queue = asyncio.Queue()
            try:
                await pacemaker_loop(queue, check_interval=0.01)
            except KeyboardInterrupt:
                pass
            triggered = queue.get_nowait()
            assert triggered.content == "overdue task"
            assert triggered.additional_kwargs["omniclaw_event"] == "scheduled_task"
            assert triggered.additional_kwargs["task_id"] == "due1"
            # After triggering, non-repeating task should be removed
            with open(temp_tasks_file) as f:
                remaining = json.loads(f.read())
            assert len(remaining) == 0

        asyncio.run(run())

    def test_repeat_task_is_rescheduled(self, mock_sleep, temp_tasks_file):
        """Daily repeat tasks should be rescheduled after triggering."""
        import omniclaw.core.heartbeat as hb
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store

        task_store.TASKS_FILE = temp_tasks_file
        hb.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        past = datetime.now() - timedelta(hours=2)
        _make_tasks_file(temp_tasks_file, [{
            "id": "repeat1",
            "target_time": past.strftime("%Y-%m-%d %H:%M:%S"),
            "description": "daily reminder",
            "repeat": "daily",
            "repeat_count": 5
        }])

        mock_sleep.side_effect = [None, KeyboardInterrupt()]

        async def run():
            queue = asyncio.Queue()
            try:
                await pacemaker_loop(queue, check_interval=0.01)
            except KeyboardInterrupt:
                pass

            with open(temp_tasks_file) as f:
                tasks = json.loads(f.read())
            assert len(tasks) == 1
            assert tasks[0]["repeat_count"] == 4
            new_time = datetime.strptime(tasks[0]["target_time"], "%Y-%m-%d %H:%M:%S")
            assert new_time > past

        asyncio.run(run())

    def test_empty_tasks_file_safe(self, mock_sleep, temp_tasks_file):
        """Empty task list should not cause errors."""
        import omniclaw.core.heartbeat as hb
        import omniclaw.core.tools.builtins as builtins
        import omniclaw.core.task_store as task_store

        task_store.TASKS_FILE = temp_tasks_file
        hb.TASKS_FILE = temp_tasks_file
        builtins.TASKS_FILE = temp_tasks_file

        _make_tasks_file(temp_tasks_file, [])

        mock_sleep.side_effect = [None, KeyboardInterrupt()]

        async def run():
            queue = asyncio.Queue()
            try:
                await pacemaker_loop(queue, check_interval=0.01)
            except KeyboardInterrupt:
                pass
            assert queue.empty()

        asyncio.run(run())
