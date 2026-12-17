"""Immutable audit log (security-relevant events).

Every entry is redacted before storage (secrets/PII never land in logs).
The in-memory store is the dev default; production persists the same
record shape to Postgres (append-only table, per-user indexes).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from app.security.redaction import redact_text


@dataclass(frozen=True)
class AuditEntry:
    entry_id: str
    user_id: str
    event: str
    task_id: str | None = None
    detail: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "entry_id": self.entry_id,
            "user_id": self.user_id,
            "event": self.event,
            "task_id": self.task_id,
            "detail": self.detail,
            "created_at": self.created_at,
        }


class InMemoryAuditLog:
    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []

    def record(self, *, user_id: str, event: str, task_id: str | None = None,
               detail: str = "") -> AuditEntry:
        entry = AuditEntry(
            entry_id=str(uuid.uuid4()),
            user_id=user_id,
            event=event,
            task_id=task_id,
            detail=redact_text(detail).text[:500],
        )
        self._entries.append(entry)
        return entry

    def list_for_user(self, user_id: str, limit: int = 100) -> list[AuditEntry]:
        rows = [e for e in self._entries if e.user_id == user_id]
        return rows[-limit:]

    def __len__(self) -> int:
        return len(self._entries)


audit_log = InMemoryAuditLog()


_audit_log_cache: InMemoryAuditLog | None = None


def get_audit_log() -> InMemoryAuditLog:
    """In-memory in dev; Postgres-backed (same interface) in production."""
    global _audit_log_cache
    if _audit_log_cache is not None:
        return _audit_log_cache
    from app.config import get_settings

    settings = get_settings()
    if settings.use_in_memory_stores:
        _audit_log_cache = audit_log
    else:
        from app.db.audit_store import PostgresAuditLog
        from app.db.session import init_db_sync

        init_db_sync(settings.database_url)
        _audit_log_cache = PostgresAuditLog(settings.database_url)
    return _audit_log_cache
