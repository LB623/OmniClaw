import json
import os
import tempfile

from .config import WORKSPACE_DIR

RUNTIME_STATUS_PATH = os.path.join(WORKSPACE_DIR, "runtime_status.json")


def write_runtime_status(thread_id: str) -> None:
    """原子记录当前主进程 PID 和线程 ID。"""
    os.makedirs(os.path.dirname(RUNTIME_STATUS_PATH), exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "thread_id": thread_id,
    }
    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=os.path.dirname(RUNTIME_STATUS_PATH),
            prefix=".runtime_status.",
            delete=False,
        ) as file:
            temp_path = file.name
            json.dump(payload, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, RUNTIME_STATUS_PATH)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def clear_runtime_status() -> None:
    """仅由当前记录对应的主进程清理运行状态。"""
    try:
        with open(RUNTIME_STATUS_PATH, "r", encoding="utf-8") as file:
            payload = json.load(file)
        if payload.get("pid") != os.getpid():
            return
        os.unlink(RUNTIME_STATUS_PATH)
    except (OSError, ValueError, TypeError):
        return


def is_runtime_online(thread_id: str) -> bool:
    """通过线程 ID 和 PID 存活性判断主程序是否在线。"""
    try:
        with open(RUNTIME_STATUS_PATH, "r", encoding="utf-8") as file:
            payload = json.load(file)
        if payload.get("thread_id") != thread_id:
            return False
        pid = payload.get("pid")
        if not isinstance(pid, int) or pid <= 0:
            return False
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, TypeError):
        return False
