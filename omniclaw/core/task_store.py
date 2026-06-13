"""SQLite-backed scheduled task storage and scheduler wake-up signaling."""

import asyncio
import calendar
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from .config import TASKS_DB_PATH, TASKS_FILE

_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
_MIGRATION_KEY = "tasks_json_migrated_v1"
_VALID_REPEAT_VALUES = {"hourly", "daily", "weekly", "monthly"}

_initialization_lock = threading.Lock()
_initialized_paths: set[str] = set()
_wakeup_lock = threading.Lock()
_wakeup_loop: Optional[asyncio.AbstractEventLoop] = None
_wakeup_event: Optional[asyncio.Event] = None


def _connect() -> sqlite3.Connection:
    parent_dir = os.path.dirname(TASKS_DB_PATH)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    connection = sqlite3.connect(TASKS_DB_PATH, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def _row_to_task(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "target_time": row["target_time"],
        "description": row["description"],
        "repeat": row["repeat"],
        "repeat_count": row["repeat_count"],
    }


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS scheduled_tasks (
            id TEXT PRIMARY KEY,
            target_time TEXT NOT NULL,
            description TEXT NOT NULL,
            repeat TEXT,
            repeat_count INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK (repeat IS NULL OR repeat IN ('hourly', 'daily', 'weekly', 'monthly')),
            CHECK (repeat_count IS NULL OR repeat_count > 0)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_scheduled_tasks_target_time
        ON scheduled_tasks(target_time)
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS task_store_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )


def _load_legacy_tasks() -> list[dict]:
    if not os.path.exists(TASKS_FILE):
        return []
    with open(TASKS_FILE, "r", encoding="utf-8") as file:
        content = file.read().strip()
    if not content:
        return []
    data = json.loads(content)
    if not isinstance(data, list):
        raise ValueError("legacy tasks.json must contain a list")
    return data


def _migrate_legacy_tasks(connection: sqlite3.Connection) -> None:
    migrated = connection.execute(
        "SELECT 1 FROM task_store_metadata WHERE key = ?",
        (_MIGRATION_KEY,),
    ).fetchone()
    if migrated:
        return

    legacy_tasks = _load_legacy_tasks()
    now = datetime.now(timezone.utc).isoformat()
    for task in legacy_tasks:
        task_id = str(task.get("id", "")).strip()
        target_time = str(task.get("target_time", "")).strip()
        description = str(task.get("description", "")).strip()
        repeat = task.get("repeat")
        repeat_count = task.get("repeat_count")
        if not task_id or not target_time or not description:
            continue
        try:
            datetime.strptime(target_time, _TIME_FORMAT)
        except ValueError:
            continue
        if repeat not in _VALID_REPEAT_VALUES:
            repeat = None
            repeat_count = None
        if repeat_count is not None and (
            not isinstance(repeat_count, int) or repeat_count <= 0
        ):
            repeat_count = None

        connection.execute(
            """
            INSERT OR IGNORE INTO scheduled_tasks (
                id, target_time, description, repeat, repeat_count, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                target_time,
                description,
                repeat,
                repeat_count,
                now,
                now,
            ),
        )

    connection.execute(
        "INSERT INTO task_store_metadata(key, value) VALUES (?, ?)",
        (_MIGRATION_KEY, now),
    )


def initialize_task_store() -> None:
    """Create the task schema and import legacy tasks.json exactly once."""
    database_path = os.path.abspath(TASKS_DB_PATH)
    with _initialization_lock:
        if database_path in _initialized_paths:
            return
        with _connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            _create_schema(connection)
            _migrate_legacy_tasks(connection)
            connection.commit()
        _initialized_paths.add(database_path)


def create_task(task: dict) -> bool:
    initialize_task_store()
    now = datetime.now(timezone.utc).isoformat()
    try:
        with _connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO scheduled_tasks (
                    id, target_time, description, repeat, repeat_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task["id"],
                    task["target_time"],
                    task["description"],
                    task.get("repeat"),
                    task.get("repeat_count"),
                    now,
                    now,
                ),
            )
            connection.commit()
    except (KeyError, sqlite3.Error):
        return False
    notify_scheduler()
    return True


def read_tasks() -> list[dict]:
    initialize_task_store()
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, target_time, description, repeat, repeat_count
            FROM scheduled_tasks
            ORDER BY target_time, id
            """
        ).fetchall()
    return [_row_to_task(row) for row in rows]


def delete_task(task_id: str) -> bool:
    initialize_task_store()
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "DELETE FROM scheduled_tasks WHERE id = ?",
            (task_id,),
        )
        connection.commit()
    if cursor.rowcount:
        notify_scheduler()
        return True
    return False


def update_task(
    task_id: str,
    *,
    target_time: Optional[str] = None,
    description: Optional[str] = None,
) -> bool:
    initialize_task_store()
    assignments = []
    values = []
    if target_time is not None:
        assignments.append("target_time = ?")
        values.append(target_time)
    if description is not None:
        assignments.append("description = ?")
        values.append(description)
    if not assignments:
        return False

    assignments.append("updated_at = ?")
    values.append(datetime.now(timezone.utc).isoformat())
    values.append(task_id)

    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            f"UPDATE scheduled_tasks SET {', '.join(assignments)} WHERE id = ?",
            values,
        )
        connection.commit()
    if cursor.rowcount:
        notify_scheduler()
        return True
    return False


def _next_repeat_time(target: datetime, repeat: str, now: datetime) -> datetime:
    next_time = target
    while next_time <= now:
        if repeat == "hourly":
            next_time += timedelta(hours=1)
        elif repeat == "daily":
            next_time += timedelta(days=1)
        elif repeat == "weekly":
            next_time += timedelta(days=7)
        elif repeat == "monthly":
            month = next_time.month + 1
            year = next_time.year
            if month > 12:
                month = 1
                year += 1
            day = min(next_time.day, calendar.monthrange(year, month)[1])
            next_time = next_time.replace(year=year, month=month, day=day)
        else:
            raise ValueError(f"unsupported repeat value: {repeat}")
    return next_time


def claim_due_tasks(now: datetime) -> tuple[list[dict], Optional[datetime]]:
    """Atomically claim due tasks, reschedule repeats, and return the next deadline."""
    initialize_task_store()
    now_text = now.strftime(_TIME_FORMAT)
    triggered: list[dict] = []

    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        due_rows = connection.execute(
            """
            SELECT id, target_time, description, repeat, repeat_count
            FROM scheduled_tasks
            WHERE target_time <= ?
            ORDER BY target_time, id
            """,
            (now_text,),
        ).fetchall()

        updated_at = datetime.now(timezone.utc).isoformat()
        for row in due_rows:
            task = _row_to_task(row)
            triggered.append(task)
            repeat = task["repeat"]
            repeat_count = task["repeat_count"]

            if not repeat or repeat_count == 1:
                connection.execute(
                    "DELETE FROM scheduled_tasks WHERE id = ?",
                    (task["id"],),
                )
                continue

            next_time = _next_repeat_time(
                datetime.strptime(task["target_time"], _TIME_FORMAT),
                repeat,
                now,
            )
            next_count = repeat_count - 1 if repeat_count is not None else None
            connection.execute(
                """
                UPDATE scheduled_tasks
                SET target_time = ?, repeat_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    next_time.strftime(_TIME_FORMAT),
                    next_count,
                    updated_at,
                    task["id"],
                ),
            )

        next_row = connection.execute(
            "SELECT target_time FROM scheduled_tasks ORDER BY target_time, id LIMIT 1"
        ).fetchone()
        connection.commit()

    next_deadline = (
        datetime.strptime(next_row["target_time"], _TIME_FORMAT)
        if next_row
        else None
    )
    return triggered, next_deadline


def bind_scheduler_wakeup() -> asyncio.Event:
    """Bind the process-wide wake-up signal to the active scheduler loop."""
    global _wakeup_loop, _wakeup_event
    loop = asyncio.get_running_loop()
    with _wakeup_lock:
        if _wakeup_loop is not loop or _wakeup_event is None:
            _wakeup_loop = loop
            _wakeup_event = asyncio.Event()
        return _wakeup_event


def notify_scheduler() -> None:
    """Wake the scheduler from synchronous tool code or another thread."""
    with _wakeup_lock:
        loop = _wakeup_loop
        event = _wakeup_event
    if loop is None or event is None or loop.is_closed():
        return
    loop.call_soon_threadsafe(event.set)
