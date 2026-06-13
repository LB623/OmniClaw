import atexit
import json
import os
import queue
import signal
import threading
import time
from datetime import datetime, timezone

_MAX_QUEUE_SIZE = 5000
_SHUTDOWN_TIMEOUT = 3.0
_STOP = object()


class JSONLEventLogger:
    def __init__(
        self,
        log_dir: str = "logs",
        *,
        register_handlers: bool = True,
    ):
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)

        self.log_queue = queue.Queue(maxsize=_MAX_QUEUE_SIZE)
        self._dropped_count = 0
        self._closed = False
        self._shutdown_lock = threading.Lock()
        self.worker_thread = threading.Thread(
            target=self._write_loop,
            name="omniclaw-audit-logger",
            daemon=True,
        )
        self.worker_thread.start()

        if register_handlers:
            atexit.register(self.shutdown)
            for sig in (signal.SIGTERM, signal.SIGINT):
                try:
                    signal.signal(sig, self._signal_handler)
                except (ValueError, OSError):
                    pass

    def _signal_handler(self, signum, frame):
        self.shutdown()
        if signum == signal.SIGINT:
            raise KeyboardInterrupt
        raise SystemExit(128 + signum)

    def _write_loop(self):
        while True:
            log_item = self.log_queue.get()
            try:
                if log_item is _STOP:
                    return

                thread_id = log_item.get("thread_id", "system")
                safe_id = (
                    "".join(c for c in thread_id if c.isalnum() or c in "-_")
                    or "default"
                )
                file_path = os.path.join(self.log_dir, f"{safe_id}.jsonl")

                with open(file_path, "a", encoding="utf-8") as file:
                    file.write(json.dumps(log_item, ensure_ascii=False) + "\n")
                    file.flush()
            except Exception as error:
                print(f"[Logger Error] 异步写日志失败: {error}")
            finally:
                self.log_queue.task_done()

    def log_event(self, thread_id: str, event: str, **kwargs) -> bool:
        log_item = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "thread_id": thread_id,
            "event": event,
            **kwargs,
        }

        with self._shutdown_lock:
            if self._closed:
                return False
            try:
                self.log_queue.put_nowait(log_item)
                return True
            except queue.Full:
                self._dropped_count += 1
                if self._dropped_count % 100 == 1:
                    print(
                        f"[Logger Warning] 队列已满，已丢弃 "
                        f"{self._dropped_count} 条日志"
                    )
                return False

    def shutdown(self, timeout: float = _SHUTDOWN_TIMEOUT) -> bool:
        """Flush queued events and stop the writer thread within timeout."""
        with self._shutdown_lock:
            if self._closed:
                return not self.worker_thread.is_alive()
            self._closed = True

            deadline = time.monotonic() + max(0.0, timeout)
            remaining = max(0.0, deadline - time.monotonic())
            try:
                self.log_queue.put(_STOP, timeout=remaining)
            except queue.Full:
                return False

            remaining = max(0.0, deadline - time.monotonic())
            self.worker_thread.join(timeout=remaining)
            return not self.worker_thread.is_alive()


audit_logger = JSONLEventLogger()
