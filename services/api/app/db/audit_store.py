"""Postgres audit log (sync) — same interface as InMemoryAuditLog."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import AuditEntry, InMemoryAuditLog
from app.db.models import AuditEntryRow
from app.db.session import make_sync_engine
from app.security.redaction import redact_text


class PostgresAuditLog(InMemoryAuditLog):
    def __init__(self, database_url: str) -> None:
        super().__init__()
        self._engine = make_sync_engine(database_url)

    def record(self, *, user_id: str, event: str, task_id: str | None = None,
               detail: str = "") -> AuditEntry:
        entry = AuditEntry(
            entry_id=str(uuid.uuid4()), user_id=user_id, event=event, task_id=task_id,
            detail=redact_text(detail).text[:500],
        )
        with Session(self._engine) as s:
            s.add(AuditEntryRow(entry_id=entry.entry_id, user_id=entry.user_id, event=entry.event,
                                task_id=entry.task_id, detail=entry.detail))
            s.commit()
        return entry

    def list_for_user(self, user_id: str, limit: int = 100) -> list[AuditEntry]:
        with Session(self._engine) as s:
            rows = s.execute(
                select(AuditEntryRow).where(AuditEntryRow.user_id == user_id)
                .order_by(AuditEntryRow.created_at).limit(limit)
            ).scalars().all()
            return [AuditEntry(entry_id=r.entry_id, user_id=r.user_id, event=r.event,
                               task_id=r.task_id, detail=r.detail,
                               created_at=r.created_at.timestamp() if r.created_at else 0.0)
                    for r in rows]
