import os
import json
import signal
import threading
import queue
import atexit
from datetime import datetime, timezone

_MAX_QUEUE_SIZE = 5000
_SHUTDOWN_TIMEOUT = 3.0


class JSONLEventLogger:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, log_dir: str = "logs"):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._init_logger(log_dir)
            return cls._instance

    def _init_logger(self, log_dir: str):
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)

        self.log_queue = queue.Queue(maxsize=_MAX_QUEUE_SIZE)
        self._dropped_count = 0
        self.worker_thread = threading.Thread(target=self._write_loop, daemon=True)
        self.worker_thread.start()

        atexit.register(self.shutdown)
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, self._signal_handler)
            except (ValueError, OSError):
                pass  # 非主线程无法注册信号处理器

    def _signal_handler(self, signum, frame):
        self.shutdown()

    def _write_loop(self):
        while True:
            log_item = self.log_queue.get()

            if log_item is None:
                self.log_queue.task_done()
                break

            try:
                thread_id = log_item.get("thread_id", "system")
                safe_id = "".join(c for c in thread_id if c.isalnum() or c in "-_") or "default"
                file_path = os.path.join(self.log_dir, f"{safe_id}.jsonl")

                with open(file_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(log_item, ensure_ascii=False) + "\n")
            except Exception as e:
                print(f"[Logger Error] 异步写日志失败: {e}")
            finally:
                self.log_queue.task_done()

    def log_event(self, thread_id: str, event: str, **kwargs):
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        log_item = {
            "ts": now_utc,
            "thread_id": thread_id,
            "event": event,
            **kwargs
        }

        try:
            self.log_queue.put_nowait(log_item)
        except queue.Full:
            self._dropped_count += 1
            if self._dropped_count % 100 == 1:
                print(f"[Logger Warning] 队列已满，已丢弃 {self._dropped_count} 条日志")

    def shutdown(self):
        try:
            self.log_queue.put_nowait(None)
        except queue.Full:
            pass  # 队列已满，尽力而为
        try:
            self.log_queue.join(timeout=_SHUTDOWN_TIMEOUT)
        except Exception:
            pass


audit_logger = JSONLEventLogger()
