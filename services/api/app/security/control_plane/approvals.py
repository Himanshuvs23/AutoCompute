"""Approval manager: user approvals bound to exact operation arguments.

Security invariants:
- Approval requests are created by the gateway (agent proposes), but only
  an authenticated **user** action (API/UI/control-plane endpoint) can
  approve — a Boolean from the LLM is never accepted anywhere.
- Grants are single-use, time-limited (5 min default), and bound to
  `sha256(canonical(tool + args))` + user + session. Tampering with
  arguments after approval invalidates the grant.
- Approvals are recorded in the audit log by the gateway.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time

from app.security.control_plane.schema import (
    ApprovalRecord,
    RiskLevel,
    new_id,
)
from app.security.redaction import redact_text


def args_hash(tool_name: str, arguments: dict) -> str:
    canonical = json.dumps({"tool": tool_name, "args": arguments}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ApprovalManager:
    def __init__(self) -> None:
        self._by_id: dict[str, ApprovalRecord] = {}

    def create_request(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str,
        tool_name: str,
        operation: str,
        arguments: dict,
        target_resource: str = "",
        destination: str = "",
        data_summary: str = "",
        risk: RiskLevel = RiskLevel.HIGH,
        reversibility: str = "irreversible",
        reason: str = "",
        ttl_seconds: float = 300,
    ) -> ApprovalRecord:
        record = ApprovalRecord(
            approval_id=new_id("apr"),
            user_id=user_id, session_id=session_id, agent_id=agent_id,
            tool_name=tool_name, operation=operation,
            args_hash=args_hash(tool_name, arguments),
            target_resource=target_resource, destination=destination,
            data_summary=redact_text(data_summary).text[:300],
            risk=risk, reversibility=reversibility, reason=reason,
            expires_at=time.time() + ttl_seconds,
        )
        self._by_id[record.approval_id] = record
        return record

    def _resolve(self, approval_id: str, user_id: str, status: str) -> ApprovalRecord | None:
        record = self._by_id.get(approval_id)
        if record is None or record.user_id != user_id:
            return None
        if record.status != "pending":
            return record
        if record.expires_at < time.time():
            record.status = "expired"
            record.resolved_at = time.time()
            return record
        record.status = status
        record.resolved_at = time.time()
        return record

    def approve(self, approval_id: str, *, user_id: str) -> tuple[str | None, ApprovalRecord | None]:
        """User-only (enforced by API auth). Returns the one-time grant token."""
        record = self._resolve(approval_id, user_id, "approved")
        if record is None or record.status != "approved":
            return None, record
        token = secrets.token_urlsafe(32)
        record.grant_token_hash = _hash_token(token)
        return token, record

    def deny(self, approval_id: str, *, user_id: str) -> ApprovalRecord | None:
        return self._resolve(approval_id, user_id, "denied")

    def cancel(self, approval_id: str, *, user_id: str) -> ApprovalRecord | None:
        return self._resolve(approval_id, user_id, "cancelled")

    def peek_grant(
        self,
        token: str | None,
        *,
        user_id: str,
        session_id: str,
        tool_name: str,
        arguments: dict,
    ) -> tuple[bool, str, ApprovalRecord | None]:
        """Validate a grant WITHOUT consuming it (dry authorization)."""
        if not token:
            return False, "missing_approval_token", None
        token_hash = _hash_token(token)
        record = next((r for r in self._by_id.values() if r.grant_token_hash == token_hash), None)
        if record is None:
            return False, "unknown_approval_token", None
        if record.status == "consumed":
            return False, "approval_already_used", record
        if record.status != "approved":
            return False, f"approval_not_approved:{record.status}", record
        if record.expires_at < time.time():
            return False, "approval_expired", record
        if record.user_id != user_id:
            return False, "approval_user_mismatch", record
        if record.session_id and session_id and record.session_id != session_id:
            return False, "approval_session_mismatch", record
        if record.tool_name != tool_name:
            return False, "approval_tool_mismatch", record
        if record.args_hash != args_hash(tool_name, arguments):
            return False, "approval_args_tampered", record
        return True, "ok", record

    def consume_grant(
        self,
        token: str | None,
        *,
        user_id: str,
        session_id: str,
        tool_name: str,
        arguments: dict,
    ) -> tuple[bool, str, ApprovalRecord | None]:
        """Validate + burn a grant. Single-use; args tampering invalidates."""
        if not token:
            return False, "missing_approval_token", None
        token_hash = _hash_token(token)
        record = next((r for r in self._by_id.values() if r.grant_token_hash == token_hash), None)
        if record is None:
            return False, "unknown_approval_token", None
        if record.status == "consumed":
            return False, "approval_already_used", record
        if record.status != "approved":
            return False, f"approval_not_approved:{record.status}", record
        if record.expires_at < time.time():
            record.status = "expired"
            return False, "approval_expired", record
        if record.user_id != user_id:
            return False, "approval_user_mismatch", record
        if record.session_id and session_id and record.session_id != session_id:
            return False, "approval_session_mismatch", record
        if record.tool_name != tool_name:
            return False, "approval_tool_mismatch", record
        if record.args_hash != args_hash(tool_name, arguments):
            return False, "approval_args_tampered", record
        record.status = "consumed"
        record.resolved_at = time.time()
        return True, "ok", record

    def pending_for_user(self, user_id: str) -> list[ApprovalRecord]:
        now = time.time()
        out = []
        for record in self._by_id.values():
            if record.user_id != user_id:
                continue
            if record.status == "pending" and record.expires_at < now:
                record.status = "expired"
            if record.status == "pending":
                out.append(record)
        return sorted(out, key=lambda r: r.created_at)


approval_manager = ApprovalManager()
