import asyncio
from datetime import datetime

from langchain_core.messages import HumanMessage

from .task_store import bind_scheduler_wakeup, claim_due_tasks

SCHEDULED_TASK_EVENT = "scheduled_task"


async def _wait_for_change_or_deadline(
    wakeup_event: asyncio.Event,
    next_deadline: datetime | None,
) -> None:
    if next_deadline is None:
        await wakeup_event.wait()
        return

    delay = max(0.0, (next_deadline - datetime.now()).total_seconds())
    try:
        await asyncio.wait_for(wakeup_event.wait(), timeout=delay)
    except TimeoutError:
        pass


async def pacemaker_loop(task_queue: asyncio.Queue):
    """Dispatch due tasks using exact deadlines and event-driven rescheduling."""
    wakeup_event = bind_scheduler_wakeup()

    while True:
        # Clear before reading the database. A concurrent change after this point
        # sets the event and prevents a lost wake-up before the next await.
        wakeup_event.clear()
        now = datetime.now()
        triggered_tasks, next_deadline = await asyncio.to_thread(
            claim_due_tasks,
            now,
        )

        for task in triggered_tasks:
            await task_queue.put(
                HumanMessage(
                    content=task["description"],
                    additional_kwargs={
                        "omniclaw_event": SCHEDULED_TASK_EVENT,
                        "task_id": task["id"],
                        "target_time": task["target_time"],
                    },
                )
            )

        await _wait_for_change_or_deadline(wakeup_event, next_deadline)
