"""Tests for the event-driven scheduled task dispatcher."""

import asyncio
from datetime import datetime, timedelta

from omniclaw.core.heartbeat import pacemaker_loop
from omniclaw.core.task_store import create_task, read_tasks, update_task


def _task(task_id: str, target: datetime, *, repeat=None, repeat_count=None) -> dict:
    return {
        "id": task_id,
        "target_time": target.strftime("%Y-%m-%d %H:%M:%S"),
        "description": f"task {task_id}",
        "repeat": repeat,
        "repeat_count": repeat_count,
    }


class TestPacemakerLoop:
    def test_due_task_is_triggered_and_removed(self, temp_task_store):
        create_task(_task("due1", datetime.now() - timedelta(seconds=1)))

        async def run():
            queue = asyncio.Queue()
            worker = asyncio.create_task(pacemaker_loop(queue))
            try:
                triggered = await asyncio.wait_for(queue.get(), timeout=1)
                assert triggered.content == "task due1"
                assert triggered.additional_kwargs["omniclaw_event"] == "scheduled_task"
                assert triggered.additional_kwargs["task_id"] == "due1"
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

        asyncio.run(run())
        assert read_tasks() == []

    def test_repeat_task_is_rescheduled_transactionally(self, temp_task_store):
        original = datetime.now() - timedelta(hours=2)
        create_task(
            _task(
                "repeat1",
                original,
                repeat="daily",
                repeat_count=5,
            )
        )

        async def run():
            queue = asyncio.Queue()
            worker = asyncio.create_task(pacemaker_loop(queue))
            try:
                await asyncio.wait_for(queue.get(), timeout=1)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

        asyncio.run(run())
        tasks = read_tasks()
        assert len(tasks) == 1
        assert tasks[0]["repeat_count"] == 4
        assert datetime.strptime(
            tasks[0]["target_time"],
            "%Y-%m-%d %H:%M:%S",
        ) > datetime.now()

    def test_new_task_wakes_scheduler_waiting_without_deadline(self, temp_task_store):
        async def run():
            queue = asyncio.Queue()
            worker = asyncio.create_task(pacemaker_loop(queue))
            try:
                await asyncio.sleep(0.05)
                create_task(_task("wake1", datetime.now() - timedelta(seconds=1)))
                triggered = await asyncio.wait_for(queue.get(), timeout=1)
                assert triggered.additional_kwargs["task_id"] == "wake1"
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

        asyncio.run(run())

    def test_earlier_update_interrupts_existing_deadline(self, temp_task_store):
        create_task(_task("move1", datetime.now() + timedelta(days=1)))

        async def run():
            queue = asyncio.Queue()
            worker = asyncio.create_task(pacemaker_loop(queue))
            try:
                await asyncio.sleep(0.05)
                new_time = (datetime.now() - timedelta(seconds=1)).strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
                assert update_task("move1", target_time=new_time)
                triggered = await asyncio.wait_for(queue.get(), timeout=1)
                assert triggered.additional_kwargs["task_id"] == "move1"
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

        asyncio.run(run())

    def test_future_task_uses_deadline_and_does_not_trigger_early(self, temp_task_store):
        create_task(_task("future1", datetime.now() + timedelta(days=1)))

        async def run():
            queue = asyncio.Queue()
            worker = asyncio.create_task(pacemaker_loop(queue))
            try:
                try:
                    await asyncio.wait_for(queue.get(), timeout=0.1)
                    assert False, "future task triggered too early"
                except TimeoutError:
                    pass
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

        asyncio.run(run())
