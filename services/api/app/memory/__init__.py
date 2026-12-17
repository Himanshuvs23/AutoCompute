"""User-scoped memory store.

Fixes the legacy prototype's global `DEFAULT_SCOPE = "default-user"` leak:
every profile/session is keyed by an explicit `user_id`. The in-memory
implementation is the dev default; the Postgres + pgvector implementation
shares this same interface (see docs/hybrid-architecture.md) so tests and the
LangGraph engine never depend on a concrete backend.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

_log = logging.getLogger("autocompute.memory")


@dataclass
class MemoryProfile:
    user_id: str
    summary: str = ""
    facts: dict[str, str] = field(default_factory=dict)
    updated_at: float = field(default_factory=time.time)


_NAME_RE = re.compile(r"\bmy name is ([A-Za-z][A-Za-z\s'-]{0,40})", re.IGNORECASE)
_PREF_RE = re.compile(r"\bi prefer ([A-Za-z0-9.+#\s-]{2,40})", re.IGNORECASE)
_LOC_RE = re.compile(r"\bi am from ([A-Za-z\s-]{2,40})", re.IGNORECASE)


class InMemoryMemoryStore:
    def __init__(self) -> None:
        self._profiles: dict[str, MemoryProfile] = {}
        self._sessions: dict[str, str] = {}  # (user_id, task_id) -> summary

    # -- profile ---------------------------------------------------------
    def get_profile(self, user_id: str) -> MemoryProfile:
        if not user_id:
            raise ValueError("user_id is required (no shared default scope)")
        return self._profiles.setdefault(user_id, MemoryProfile(user_id=user_id))

    def extract_facts(self, text: str) -> dict[str, str]:
        facts: dict[str, str] = {}
        m = _NAME_RE.search(text or "")
        if m:
            facts["name"] = m.group(1).strip()
        m = _PREF_RE.search(text or "")
        if m:
            facts["preferred"] = m.group(1).strip()
        m = _LOC_RE.search(text or "")
        if m:
            facts["location"] = m.group(1).strip()
        return facts

    def update_from_turn(
        self, *, user_id: str, task_id: str, user_text: str, assistant_text: str
    ) -> MemoryProfile:
        profile = self.get_profile(user_id)
        profile.facts.update(self.extract_facts(user_text))
        sess_key = f"{user_id}:{task_id}"
        prior = self._sessions.get(sess_key, "")
        combined = f"{prior} User: {user_text[:220]} Assistant: {assistant_text[:220]}".strip()
        self._sessions[sess_key] = combined[-1200:]
        profile.updated_at = time.time()
        return profile

    def context_for(self, user_id: str, task_id: str | None = None) -> str:
        profile = self.get_profile(user_id)
        parts: list[str] = []
        if profile.summary:
            parts.append(f"User profile summary: {profile.summary}")
        if profile.facts:
            parts.append("Known user facts: " + ", ".join(f"{k}={v}" for k, v in profile.facts.items()))
        if task_id:
            sess = self._sessions.get(f"{user_id}:{task_id}", "")
            if sess:
                parts.append(f"Session summary: {sess}")
        return "\n".join(parts)


# Process-wide dev store (Postgres store selected by factory in production).
memory_store = InMemoryMemoryStore()

_memory_store_cache: InMemoryMemoryStore | None = None


def get_memory_store() -> InMemoryMemoryStore:
    """In-memory in dev; Postgres-backed (same interface) in production."""
    global _memory_store_cache
    if _memory_store_cache is not None:
        return _memory_store_cache
    from app.config import get_settings

    settings = get_settings()
    if settings.use_in_memory_stores:
        _memory_store_cache = memory_store
    else:
        from app.db.memory_store import PostgresMemoryStore
        from app.db.session import init_db_sync

        init_db_sync(settings.database_url)
        _memory_store_cache = PostgresMemoryStore(settings.database_url)
    return _memory_store_cache


def build_planner_context(user_id: str, task_id: str | None = None) -> str:
    """Profile context + confirmed/high-confidence habit entries for planning."""
    base = get_memory_store().context_for(user_id, task_id)
    lines: list[str] = []
    try:
        from app.db.memory_entries import get_memory_entries_store

        for entry in get_memory_entries_store().list_for_user(user_id):
            if entry.confirmed or entry.confidence >= 0.7:
                lines.append(f"- [{entry.namespace}] {entry.key}: {entry.value}")
    except Exception as exc:  # noqa: BLE001 - memory must never block a run
        _log.debug("habit context load failed: %s", exc)
    parts = [base]
    if lines:
        parts.append(
            "User habits & preferences (learned; reviewable in Settings \u2192 Memory):\n"
            + "\n".join(lines[:20])
        )
    return "\n".join(p for p in parts if p)[:2400]
