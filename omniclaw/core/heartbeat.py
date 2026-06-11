import os
import asyncio
import calendar
from datetime import datetime, timedelta
from langchain_core.messages import HumanMessage
from .task_store import read_tasks, write_tasks, TASKS_FILE

SCHEDULED_TASK_EVENT = "scheduled_task"


async def pacemaker_loop(task_queue: asyncio.Queue, check_interval: int = 10):
    while True:
        if not os.path.exists(TASKS_FILE):
            await asyncio.sleep(check_interval)
            continue

        # 注意：tasks.json 中存储的是本地时间 (naive datetime)。
        # 后续应迁移为 UTC + tz 字段，见 docs/reviews/internal-code-review-20250611.md 维护 7。
        now = datetime.now()
        pending_tasks = []
        triggered_tasks = []

        tasks = read_tasks()

        if not tasks:
            await asyncio.sleep(check_interval)
            continue

        for t in tasks:
            try:
                target_dt = datetime.strptime(t["target_time"], "%Y-%m-%d %H:%M:%S")
                # 使用 > 而非 >= 防止写文件失败导致下一轮重复触发
                already_triggered = t.get("_triggered_at") == t["target_time"]
                if now > target_dt and not already_triggered:
                    t["_triggered_at"] = t["target_time"]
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
                            try:
                                next_dt = target_dt.replace(year=year, month=month, day=day)
                            except ValueError:
                                # DST 切换日等边界情况，回退到 +30 天近似
                                next_dt = target_dt + timedelta(days=30)
                        else:
                            continue

                        t["target_time"] = next_dt.strftime("%Y-%m-%d %H:%M:%S")
                        pending_tasks.append(t)
                else:
                    pending_tasks.append(t)
            except Exception:
                pass

        if triggered_tasks:
            write_tasks(pending_tasks)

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

        await asyncio.sleep(check_interval)
