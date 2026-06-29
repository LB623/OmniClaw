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

DEFAULT_CONTEXT_TOKEN_BUDGET = 12000
DEFAULT_MODEL_CONTEXT_WINDOW = 65536
DEFAULT_CONTEXT_OUTPUT_RESERVE_TOKENS = 1024
DEFAULT_CONTEXT_SAFETY_MARGIN_PERCENT = 10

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


def parse_context_token_budget(value) -> int:
    """Parse a positive historical-message token budget."""
    try:
        budget = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("上下文 Token 预算必须是正整数。") from exc
    if budget <= 0:
        raise ValueError("上下文 Token 预算必须是正整数。")
    return budget


def load_context_token_budget() -> int:
    """Load the startup budget, falling back when the environment is invalid."""
    try:
        return parse_context_token_budget(
            os.getenv(
                "OMNICLAW_CONTEXT_TOKEN_BUDGET",
                str(DEFAULT_CONTEXT_TOKEN_BUDGET),
            )
        )
    except ValueError:
        return DEFAULT_CONTEXT_TOKEN_BUDGET


def load_model_context_window() -> int:
    try:
        value = int(os.getenv(
            "OMNICLAW_MODEL_CONTEXT_WINDOW",
            str(DEFAULT_MODEL_CONTEXT_WINDOW),
        ))
    except ValueError:
        return DEFAULT_MODEL_CONTEXT_WINDOW
    return value if value > 0 else DEFAULT_MODEL_CONTEXT_WINDOW


def load_context_output_reserve_tokens() -> int:
    try:
        value = int(os.getenv(
            "OMNICLAW_CONTEXT_OUTPUT_RESERVE_TOKENS",
            str(DEFAULT_CONTEXT_OUTPUT_RESERVE_TOKENS),
        ))
    except ValueError:
        return DEFAULT_CONTEXT_OUTPUT_RESERVE_TOKENS
    return value if value >= 0 else DEFAULT_CONTEXT_OUTPUT_RESERVE_TOKENS


def load_context_safety_margin_percent() -> int:
    try:
        value = int(os.getenv(
            "OMNICLAW_CONTEXT_SAFETY_MARGIN_PERCENT",
            str(DEFAULT_CONTEXT_SAFETY_MARGIN_PERCENT),
        ))
    except ValueError:
        return DEFAULT_CONTEXT_SAFETY_MARGIN_PERCENT
    if not 0 <= value < 100:
        return DEFAULT_CONTEXT_SAFETY_MARGIN_PERCENT
    return value


def ensure_workspace() -> None:
    """按需创建工作区目录，仅在首次调用时执行实际 I/O。"""
    for d in _WORKSPACE_DIRS:
        os.makedirs(d, exist_ok=True)
