"""任务持久化的共享状态——锁、路径常量与安全的读写辅助。

`builtins.py` 和 `heartbeat.py` 都从此模块导入，避免跨模块共享可变全局对象。
"""

import json
import threading
import os
from typing import Optional

from .config import TASKS_FILE

tasks_lock = threading.Lock()


def read_tasks() -> list:
    """线程安全地读取任务列表，解析失败时返回空列表。"""
    with tasks_lock:
        if not os.path.exists(TASKS_FILE):
            return []
        try:
            with open(TASKS_FILE, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    return []
                return json.loads(content)
        except Exception:
            return []


def write_tasks(tasks: list) -> bool:
    """线程安全地写入任务列表，成功返回 True。"""
    with tasks_lock:
        try:
            with open(TASKS_FILE, "w", encoding="utf-8") as f:
                json.dump(tasks, f, ensure_ascii=False, indent=2)
            return True
        except Exception:
            return False
