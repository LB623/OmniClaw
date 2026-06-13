import os

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.dirname(CORE_DIR)
PROJECT_ROOT = os.path.dirname(PACKAGE_DIR)

WORKSPACE_DIR = os.getenv("OMNICLAW_WORKSPACE", os.path.join(PROJECT_ROOT, "workspace"))

DB_PATH = os.path.join(WORKSPACE_DIR, "state.sqlite3")
TASKS_DB_PATH = os.path.join(WORKSPACE_DIR, "tasks.sqlite3")
MEMORY_DIR = os.path.join(WORKSPACE_DIR, "memory")
FILE_BACKUP_DIR = os.path.join(WORKSPACE_DIR, "backups", "office")
PERSONAS_DIR = os.path.join(WORKSPACE_DIR, "personas")
SCRIPTS_DIR = os.path.join(WORKSPACE_DIR, "scripts")
OFFICE_DIR = os.path.join(WORKSPACE_DIR, "office")
SKILLS_DIR = os.path.join(OFFICE_DIR, "skills")
ARTIFACTS_DIR = os.path.join(WORKSPACE_DIR, "artifacts")
TASKS_FILE = os.path.join(WORKSPACE_DIR, "tasks.json")

_WORKSPACE_DIRS = [
    WORKSPACE_DIR,
    MEMORY_DIR,
    FILE_BACKUP_DIR,
    PERSONAS_DIR,
    SCRIPTS_DIR,
    OFFICE_DIR,
    SKILLS_DIR,
    ARTIFACTS_DIR,
]


def ensure_workspace() -> None:
    """按需创建工作区目录，仅在首次调用时执行实际 I/O。"""
    for d in _WORKSPACE_DIRS:
        os.makedirs(d, exist_ok=True)
