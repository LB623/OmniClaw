import hashlib
import json
import os
import sqlite3
from dataclasses import dataclass

from langchain_core.messages import messages_from_dict, messages_to_dict

from .context import estimate_messages_tokens


@dataclass(frozen=True)
class ArchivedContextSegment:
    segment_id: int
    thread_id: str
    messages: list
    summary: str
    message_count: int
    token_count: int
    content_sha256: str


class ContextArchiveStore:
    """Append-only storage for messages removed from the active context window."""

    def __init__(self, db_path: str):
        self.db_path = f"{db_path}.manual"

    def _connect(self):
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS context_archive_segments (
                segment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                start_message_id TEXT NOT NULL,
                end_message_id TEXT NOT NULL,
                messages_json TEXT NOT NULL,
                summary TEXT NOT NULL,
                message_count INTEGER NOT NULL,
                token_count INTEGER NOT NULL,
                content_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(thread_id, content_sha256)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_context_archive_thread_segment
            ON context_archive_segments(thread_id, segment_id)
            """
        )
        return conn

    def archive_messages(
        self,
        *,
        thread_id: str,
        messages: list,
        summary: str,
    ) -> int:
        if not messages:
            raise ValueError("归档消息不能为空。")
        message_ids = [getattr(message, "id", None) for message in messages]
        if any(not message_id for message_id in message_ids):
            raise ValueError("归档消息必须具有稳定 ID。")

        serialized = messages_to_dict(messages)
        messages_json = json.dumps(
            serialized,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        content_sha256 = hashlib.sha256(
            messages_json.encode("utf-8")
        ).hexdigest()
        values = (
            thread_id,
            message_ids[0],
            message_ids[-1],
            messages_json,
            summary,
            len(messages),
            estimate_messages_tokens(messages),
            content_sha256,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO context_archive_segments(
                    thread_id,
                    start_message_id,
                    end_message_id,
                    messages_json,
                    summary,
                    message_count,
                    token_count,
                    content_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
            row = conn.execute(
                """
                SELECT segment_id
                FROM context_archive_segments
                WHERE thread_id = ? AND content_sha256 = ?
                """,
                (thread_id, content_sha256),
            ).fetchone()
        if row is None:
            raise RuntimeError("上下文归档写入后无法读取。")
        return int(row[0])

    def load_segment(self, segment_id: int) -> ArchivedContextSegment | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT thread_id, messages_json, summary, message_count,
                       token_count, content_sha256
                FROM context_archive_segments
                WHERE segment_id = ?
                """,
                (segment_id,),
            ).fetchone()
        if row is None:
            return None
        actual_sha256 = hashlib.sha256(row[1].encode("utf-8")).hexdigest()
        if actual_sha256 != row[5]:
            raise ValueError(f"上下文归档段 {segment_id} 完整性校验失败。")
        return ArchivedContextSegment(
            segment_id=segment_id,
            thread_id=row[0],
            messages=messages_from_dict(json.loads(row[1])),
            summary=row[2],
            message_count=int(row[3]),
            token_count=int(row[4]),
            content_sha256=row[5],
        )

    def list_segments(self, thread_id: str) -> list[ArchivedContextSegment]:
        with self._connect() as conn:
            segment_ids = [
                int(row[0])
                for row in conn.execute(
                    """
                    SELECT segment_id
                    FROM context_archive_segments
                    WHERE thread_id = ?
                    ORDER BY segment_id
                    """,
                    (thread_id,),
                ).fetchall()
            ]
        return [
            segment
            for segment_id in segment_ids
            if (segment := self.load_segment(segment_id)) is not None
        ]
