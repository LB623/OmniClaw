import json

import entry.monitor as monitor


def _reset_state():
    monitor.state = monitor.DashboardState()


def test_visible_events_keeps_newest_entries():
    _reset_state()
    monitor.state.events.extend(f"event-{index}" for index in range(10))

    assert monitor._visible_events(terminal_height=10) == [
        "event-7",
        "event-8",
        "event-9",
    ]


def test_ai_message_resets_stale_tool_state():
    _reset_state()
    monitor.state.active_tool = "fetch_https_text"
    monitor.state.active_tool_args = '{"url": "https://example.com"}'

    monitor.process_event(json.dumps({
        "ts": "2026-06-13T12:28:55Z",
        "event": "ai_message",
    }))

    assert monitor.state.active_tool == "等待指令..."
    assert monitor.state.active_tool_args == "{}"
    assert monitor.state.system_status == "休眠中 (Listening)"


def test_tail_f_does_not_skip_lines_appended_during_history_replay(tmp_path):
    _reset_state()
    log_file = tmp_path / "events.jsonl"
    log_file.write_text("history-1\nhistory-2\n", encoding="utf-8")
    lines = monitor.tail_f(str(log_file))

    assert next(lines) == "history-1"
    with log_file.open("a", encoding="utf-8") as file:
        file.write("live-1\n")

    assert next(lines) == "history-2"
    assert next(lines) == "live-1\n"


def test_tail_f_stops_when_thread_changes(tmp_path):
    _reset_state()
    log_file = tmp_path / "events.jsonl"
    log_file.write_text("history-1\nhistory-2\n", encoding="utf-8")
    changed = False
    lines = monitor.tail_f(
        str(log_file),
        should_stop=lambda: changed,
    )

    assert next(lines) == "history-1"
    changed = True

    assert list(lines) == []


def test_reset_dashboard_state_clears_previous_thread():
    _reset_state()
    monitor.state.events.append("old event")
    monitor.state.active_tool = "old tool"
    monitor.state.latest_result = "old result"
    monitor.state.last_update_ts = "20:00:00"

    monitor._reset_dashboard_state()

    assert list(monitor.state.events) == []
    assert monitor.state.active_tool == "等待指令..."
    assert monitor.state.latest_result == "暂无结果"
    assert monitor.state.last_update_ts == ""


def test_runtime_stopped_marks_main_process_offline():
    _reset_state()
    monitor.state.runtime_online = True

    monitor.process_event(json.dumps({
        "ts": "2026-06-13T12:46:02Z",
        "event": "runtime_stopped",
        "reason": "exit",
    }))

    assert monitor.state.runtime_online is False
    assert monitor.state.active_tool == "未运行"
    assert monitor.state.system_status == "主程序已退出"
    assert "等待 OmniClaw 再次启动" in monitor.state.latest_result


def test_runtime_started_marks_main_process_online():
    _reset_state()

    monitor.process_event(json.dumps({
        "ts": "2026-06-13T12:47:00Z",
        "event": "runtime_started",
    }))

    assert monitor.state.runtime_online is True
    assert monitor.state.active_tool == "等待指令..."
    assert monitor.state.system_status == "在线，等待指令"


def test_sync_runtime_status_marks_missing_process_offline(monkeypatch):
    _reset_state()
    monitor.state.runtime_online = True
    monkeypatch.setattr(
        monitor,
        "is_runtime_online",
        lambda thread_id: False,
    )

    monitor._sync_runtime_status("thread-1")

    assert monitor.state.runtime_online is False
    assert monitor.state.active_tool == "未运行"
    assert monitor.state.system_status == "主程序已退出"


def test_sync_runtime_status_marks_live_process_online(monkeypatch):
    _reset_state()
    monkeypatch.setattr(
        monitor,
        "is_runtime_online",
        lambda thread_id: True,
    )

    monitor._sync_runtime_status("thread-1")

    assert monitor.state.runtime_online is True
    assert monitor.state.active_tool == "等待指令..."
    assert monitor.state.system_status == "在线，等待指令"
