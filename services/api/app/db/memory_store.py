"""Postgres memory store (sync) — same interface as InMemoryMemoryStore."""

from __future__ import annotations

import time

from sqlalchemy.orm import Session

from app.db.models import MemoryProfileRow, SessionSummaryRow
from app.db.session import make_sync_engine
from app.memory import InMemoryMemoryStore, MemoryProfile


class PostgresMemoryStore(InMemoryMemoryStore):
    def __init__(self, database_url: str) -> None:
        super().__init__()
        self._engine = make_sync_engine(database_url)

    def get_profile(self, user_id: str) -> MemoryProfile:
        if not user_id:
            raise ValueError("user_id is required (no shared default scope)")
        with Session(self._engine) as s:
            row = s.get(MemoryProfileRow, user_id)
            if row is None:
                return MemoryProfile(user_id=user_id)
            return MemoryProfile(user_id=row.user_id, summary=row.summary or "",
                                 facts=dict(row.facts or {}),
                                 updated_at=row.updated_at.timestamp() if row.updated_at else time.time())

    def update_from_turn(self, *, user_id: str, task_id: str, user_text: str,
                         assistant_text: str) -> MemoryProfile:
        profile = self.get_profile(user_id)
        profile.facts.update(self.extract_facts(user_text))
        prior = ""
        with Session(self._engine) as s:
            sess_row = s.get(SessionSummaryRow, (user_id, task_id)) if task_id else None
            if sess_row:
                prior = sess_row.summary or ""
        combined = f"{prior} User: {user_text[:220]} Assistant: {assistant_text[:220]}".strip()
        combined = combined[-1200:]
        with Session(self._engine) as s:
            row = s.get(MemoryProfileRow, user_id)
            if row is None:
                s.add(MemoryProfileRow(user_id=user_id, summary=profile.summary, facts=profile.facts))
            else:
                row.facts = dict(profile.facts)
            if task_id:
                sess_row = s.get(SessionSummaryRow, (user_id, task_id))
                if sess_row is None:
                    s.add(SessionSummaryRow(user_id=user_id, task_id=task_id, summary=combined))
                else:
                    sess_row.summary = combined
            s.commit()
        return profile

    def context_for(self, user_id: str, task_id: str | None = None) -> str:
        profile = self.get_profile(user_id)
        parts: list[str] = []
        if profile.summary:
            parts.append(f"User profile summary: {profile.summary}")
        if profile.facts:
            parts.append("Known user facts: " + ", ".join(f"{k}={v}" for k, v in profile.facts.items()))
        if task_id:
            with Session(self._engine) as s:
                sess_row = s.get(SessionSummaryRow, (user_id, task_id))
                if sess_row and sess_row.summary:
                    parts.append(f"Session summary: {sess_row.summary}")
        return "\n".join(parts)
