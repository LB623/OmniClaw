import os
import json
import asyncio
import calendar
from datetime import datetime, timedelta
from langchain_core.messages import HumanMessage
from .config import TASKS_FILE
from .tools.builtins import tasks_lock

SCHEDULED_TASK_EVENT = "scheduled_task"


async def pacemaker_loop(task_queue: asyncio.Queue, check_interval: int = 10):
    while True:
        await asyncio.sleep(check_interval)

        if not os.path.exists(TASKS_FILE):
            continue

        now = datetime.now()
        pending_tasks = []
        triggered_tasks = []

        with tasks_lock:
            try:
                with open(TASKS_FILE, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if not content:
                        continue
                    tasks = json.loads(content)
            except Exception:
                continue

            if not tasks:
                continue

            for t in tasks:
                try:
                    target_dt = datetime.strptime(t["target_time"], "%Y-%m-%d %H:%M:%S")
                    if now >= target_dt:
                        triggered_tasks.append(t)

                        repeat_freq = t.get("repeat")
                        if repeat_freq:
                            repeat_count = t.get("repeat_count")

                            if repeat_count is not None:
                                if repeat_count <= 1:
                                    continue
                                else:
                                    t["repeat_count"] = repeat_count - 1

                            if repeat_freq == "hourly":
                                next_dt = target_dt + timedelta(hours=1)
                            elif repeat_freq == "daily":
                                next_dt = target_dt + timedelta(days=1)
                            elif repeat_freq == "weekly":
                                next_dt = target_dt + timedelta(days=7)
                            elif repeat_freq == "monthly":
                                month = target_dt.month + 1
                                year = target_dt.year
                                if month > 12:
                                    month = 1
                                    year += 1
                                last_day = calendar.monthrange(year, month)[1]
                                day = min(target_dt.day, last_day)
                                next_dt = target_dt.replace(year=year, month=month, day=day)
                            else:
                                continue

                            t["target_time"] = next_dt.strftime("%Y-%m-%d %H:%M:%S")
                            pending_tasks.append(t)
                    else:
                        pending_tasks.append(t)
                except Exception:
                    pass

            if triggered_tasks:
                try:
                    with open(TASKS_FILE, "w", encoding="utf-8") as f:
                        json.dump(pending_tasks, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass

        for t in triggered_tasks:
            await task_queue.put(
                HumanMessage(
                    content=t["description"],
                    additional_kwargs={
                        "omniclaw_event": SCHEDULED_TASK_EVENT,
                        "task_id": t.get("id", ""),
                        "target_time": t.get("target_time", ""),
                    },
                )
            )
