import hashlib
import os
import tempfile
from datetime import datetime, timezone

from langchain_core.messages import ToolMessage

from .config import ARTIFACTS_DIR, WORKSPACE_DIR


def _artifact_threshold() -> int:
    raw_value = os.getenv("OMNICLAW_ARTIFACT_THRESHOLD_CHARS", "6000")
    try:
        value = int(raw_value)
    except ValueError:
        return 6000
    return value if value > 0 else 6000


def save_text_artifact(content: str, *, tool_name: str) -> str:
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_tool_name = "".join(
        character if character.isalnum() or character in "-_" else "_"
        for character in tool_name
    )[:40] or "tool"
    filename = f"{timestamp}-{safe_tool_name}-{digest}.txt"
    target = os.path.join(ARTIFACTS_DIR, filename)

    descriptor, temp_path = tempfile.mkstemp(
        prefix=".omniclaw-artifact-",
        dir=ARTIFACTS_DIR,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, target)
    except Exception:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
        raise

    return os.path.relpath(target, WORKSPACE_DIR)


def compact_tool_messages(messages: list) -> list:
    threshold = _artifact_threshold()
    compacted = []
    for message in messages:
        if not isinstance(message, ToolMessage):
            compacted.append(message)
            continue

        content = str(message.content) if message.content is not None else ""
        if len(content) <= threshold:
            compacted.append(message)
            continue

        artifact_path = save_text_artifact(
            content,
            tool_name=getattr(message, "name", "tool") or "tool",
        )
        preview = content[: min(2000, threshold // 2)]
        compact_content = (
            f"{preview}\n\n"
            f"...[工具结果共 {len(content)} 字符，完整内容已保存至 "
            f"{artifact_path}]"
        )
        compacted.append(message.model_copy(update={"content": compact_content}))
    return compacted
