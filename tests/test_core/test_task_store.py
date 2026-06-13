import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from omniclaw.core.task_store import (
    claim_due_tasks,
    create_task,
    initialize_task_store,
    read_tasks,
)


def test_legacy_json_is_migrated_once(temp_task_store, monkeypatch):
    import omniclaw.core.task_store as task_store

    legacy_path = temp_task_store.parent / "tasks.json"
    legacy_path.write_text(
        json.dumps([
            {
                "id": "legacy1",
                "target_time": "2099-01-01 00:00:00",
                "description": "legacy task",
                "repeat": None,
                "repeat_count": None,
            }
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(task_store, "TASKS_FILE", str(legacy_path))

    initialize_task_store()
    initialize_task_store()

    tasks = read_tasks()
    assert [task["id"] for task in tasks] == ["legacy1"]


def test_claim_due_tasks_is_atomic_and_returns_next_deadline(temp_task_store):
    now = datetime.now()
    create_task({
        "id": "due",
        "target_time": (now - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"),
        "description": "due",
        "repeat": None,
        "repeat_count": None,
    })
    future = now + timedelta(days=1)
    create_task({
        "id": "future",
        "target_time": future.strftime("%Y-%m-%d %H:%M:%S"),
        "description": "future",
        "repeat": None,
        "repeat_count": None,
    })

    claimed, next_deadline = claim_due_tasks(now)
    claimed_again, _ = claim_due_tasks(now)

    assert [task["id"] for task in claimed] == ["due"]
    assert claimed_again == []
    assert next_deadline == datetime.strptime(
        future.strftime("%Y-%m-%d %H:%M:%S"),
        "%Y-%m-%d %H:%M:%S",
    )


def test_concurrent_creates_do_not_overwrite_each_other(temp_task_store):
    target_time = (datetime.now() + timedelta(days=1)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    def insert(index: int) -> bool:
        return create_task({
            "id": f"task-{index}",
            "target_time": target_time,
            "description": f"task {index}",
            "repeat": None,
            "repeat_count": None,
        })

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(insert, range(20)))

    assert all(results)
    assert len(read_tasks()) == 20
