import json

from omniclaw.core.logger import JSONLEventLogger


def test_shutdown_flushes_all_queued_events(tmp_path):
    logger = JSONLEventLogger(str(tmp_path), register_handlers=False)
    for index in range(50):
        assert logger.log_event(
            thread_id="thread-1",
            event="test",
            index=index,
        )

    assert logger.shutdown(timeout=2)

    lines = (tmp_path / "thread-1.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines]
    assert [event["index"] for event in events] == list(range(50))


def test_shutdown_is_idempotent_and_rejects_new_events(tmp_path):
    logger = JSONLEventLogger(str(tmp_path), register_handlers=False)

    assert logger.shutdown(timeout=1)
    assert logger.shutdown(timeout=1)
    assert not logger.log_event("thread-1", "after-close")


def test_thread_id_is_sanitized_for_log_filename(tmp_path):
    logger = JSONLEventLogger(str(tmp_path), register_handlers=False)
    logger.log_event("../../unsafe", "test")
    assert logger.shutdown(timeout=1)

    assert (tmp_path / "unsafe.jsonl").exists()
