"""Tamper-evident audit log (hash-chained, append-only).

Agents have no write path here except through the gateway, and no
mutation API exists at all: entries are frozen dataclasses in a private
list, each chained to the previous entry's hash. `verify_chain()`
detects any tampering. Details are secret-redacted before storage.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass

from app.security.redaction import redact_text

POLICY_VERSION = "2026.12.1"


@dataclass(frozen=True)
class AuditEvent:
    event_id: str
    timestamp: float
    user_id: str
    session_id: str
    agent_id: str
    tool_id: str
    operation: str
    resource_scope: str
    risk: str
    decision: str
    approval_ref: str = ""
    execution_result: str = ""
    failure_reason: str = ""
    policy_version: str = POLICY_VERSION
    prev_hash: str = ""
    entry_hash: str = ""

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id, "timestamp": self.timestamp,
            "user_id": self.user_id, "session_id": self.session_id,
            "agent_id": self.agent_id, "tool_id": self.tool_id,
            "operation": self.operation, "resource_scope": self.resource_scope,
            "risk": self.risk, "decision": self.decision,
            "approval_ref": self.approval_ref,
            "execution_result": self.execution_result,
            "failure_reason": self.failure_reason,
            "policy_version": self.policy_version,
            "prev_hash": self.prev_hash, "entry_hash": self.entry_hash,
        }


def _compute_hash(payload: dict, prev_hash: str) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


class AuditLogger:
    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    def record(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str,
        tool_id: str,
        operation: str,
        resource_scope: str = "",
        risk: str = "low",
        decision: str = "allow",
        approval_ref: str = "",
        execution_result: str = "",
        failure_reason: str = "",
    ) -> AuditEvent:
        prev_hash = self._events[-1].entry_hash if self._events else "GENESIS"
        payload = {
            "event_id": f"evt_{uuid.uuid4().hex[:16]}",
            "timestamp": time.time(),
            "user_id": user_id, "session_id": session_id, "agent_id": agent_id,
            "tool_id": tool_id, "operation": operation,
            "resource_scope": redact_text(resource_scope).text[:200],
            "risk": risk, "decision": decision,
            "approval_ref": approval_ref,
            "execution_result": redact_text(execution_result).text[:500],
            "failure_reason": redact_text(failure_reason).text[:500],
            "policy_version": POLICY_VERSION,
        }
        event = AuditEvent(prev_hash=prev_hash,
                           entry_hash=_compute_hash(payload, prev_hash),
                           **payload)
        self._events.append(event)
        return event

    def verify_chain(self) -> bool:
        prev = "GENESIS"
        for event in self._events:
            payload = {k: v for k, v in event.to_dict().items()
                       if k not in ("prev_hash", "entry_hash")}
            if event.prev_hash != prev or event.entry_hash != _compute_hash(payload, prev):
                return False
            prev = event.entry_hash
        return True

    def list_for_user(self, user_id: str, limit: int = 100) -> list[AuditEvent]:
        return [e for e in self._events if e.user_id == user_id][-limit:]

    def suspicious_activity(self, user_id: str, *, min_denials: int = 5) -> list[AuditEvent]:
        denied = [e for e in self._events
                  if e.user_id == user_id and e.decision in ("deny", "blocked_by_global_policy")]
        return denied[-min_denials:] if len(denied) >= min_denials else []

    def __len__(self) -> int:
        return len(self._events)


audit_logger = AuditLogger()
