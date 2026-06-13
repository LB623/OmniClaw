import json
import os

from omniclaw.core import runtime_status


def test_runtime_status_tracks_current_process(tmp_path, monkeypatch):
    status_path = tmp_path / "runtime_status.json"
    monkeypatch.setattr(
        runtime_status,
        "RUNTIME_STATUS_PATH",
        str(status_path),
    )

    runtime_status.write_runtime_status("thread-1")

    assert runtime_status.is_runtime_online("thread-1")
    assert not runtime_status.is_runtime_online("thread-2")
    assert json.loads(status_path.read_text())["pid"] == os.getpid()

    runtime_status.clear_runtime_status()
    assert not status_path.exists()


def test_runtime_status_rejects_dead_process(tmp_path, monkeypatch):
    status_path = tmp_path / "runtime_status.json"
    status_path.write_text(
        json.dumps({"pid": 99999999, "thread_id": "thread-1"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        runtime_status,
        "RUNTIME_STATUS_PATH",
        str(status_path),
    )

    assert not runtime_status.is_runtime_online("thread-1")
