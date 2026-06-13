import os
import re
import tempfile
import uuid
from datetime import datetime, timezone

from .config import WORKSPACE_DIR

DEFAULT_THREAD_ID = "local_geek_master_v4_single_agent"
CURRENT_THREAD_PATH = os.path.join(WORKSPACE_DIR, "current_thread_id")
_VALID_THREAD_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _is_valid_thread_id(thread_id: str) -> bool:
    return bool(_VALID_THREAD_ID.fullmatch(thread_id))


def load_current_thread_id(default_thread_id: str = DEFAULT_THREAD_ID) -> str:
    """读取当前线程指针；无有效持久化值时使用配置默认值。"""
    try:
        with open(CURRENT_THREAD_PATH, "r", encoding="utf-8") as file:
            thread_id = file.read().strip()
        if _is_valid_thread_id(thread_id):
            return thread_id
    except OSError:
        pass
    return default_thread_id


def save_current_thread_id(thread_id: str) -> None:
    """原子保存当前线程指针，不修改任何 checkpoint 数据。"""
    if not _is_valid_thread_id(thread_id):
        raise ValueError("线程 ID 只能包含字母、数字、点、下划线和连字符。")

    os.makedirs(os.path.dirname(CURRENT_THREAD_PATH), exist_ok=True)
    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=os.path.dirname(CURRENT_THREAD_PATH),
            prefix=".current_thread_id.",
            delete=False,
        ) as file:
            temp_path = file.name
            file.write(thread_id)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, CURRENT_THREAD_PATH)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def create_new_thread_id() -> str:
    """创建并持久化一个没有历史 checkpoint 的新线程 ID。"""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    thread_id = f"omniclaw_{timestamp}_{uuid.uuid4().hex[:8]}"
    save_current_thread_id(thread_id)
    return thread_id
