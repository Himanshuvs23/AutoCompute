"""Capability manager: issue/validate/revoke short-lived scoped tokens.

Tokens are bearer secrets shown **once** at issuance; only SHA-256 hashes
are stored. Validation checks expiry, revocation, execution budget,
user/session binding, tool, and resource scope. Revocation is immediate
and also happens automatically on kill-switch trip (via gateway).
"""

from __future__ import annotations

import hashlib
import secrets
import time

from app.security.control_plane.schema import (
    Capability,
    PermissionLevel,
    RiskLevel,
    new_id,
)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class CapabilityManager:
    def __init__(self) -> None:
        self._by_hash: dict[str, Capability] = {}
        self._by_id: dict[str, Capability] = {}

    def issue(
        self,
        *,
        user_id: str,
        session_id: str,
        tool_name: str,
        description: str = "",
        risk: RiskLevel = RiskLevel.MEDIUM,
        required_permission: PermissionLevel = PermissionLevel.RESTRICTED,
        resource_scope: str = "*",
        allowed_operations: tuple[str, ...] = ("execute",),
        allowed_destinations: tuple[str, ...] = (),
        approval_requirement: str = "none",
        max_executions: int = 10,
        ttl_seconds: float = 900,
        capability_id: str | None = None,
    ) -> tuple[str, Capability]:
        token = secrets.token_urlsafe(32)
        cap = Capability(
            capability_id=capability_id or new_id("cap"),
            token_hash=_hash_token(token),
            user_id=user_id, session_id=session_id, tool_name=tool_name,
            description=description, risk=risk,
            required_permission=required_permission,
            resource_scope=resource_scope,
            allowed_operations=allowed_operations,
            allowed_destinations=allowed_destinations,
            approval_requirement=approval_requirement,
            max_executions=max_executions,
            expires_at=time.time() + ttl_seconds,
        )
        self._by_hash[cap.token_hash] = cap
        self._by_id[cap.capability_id] = cap
        return token, cap

    def validate(
        self,
        token: str | None,
        *,
        user_id: str,
        session_id: str,
        tool_name: str,
        resource_scope: str = "*",
    ) -> tuple[bool, str, Capability | None]:
        if not token:
            return False, "missing_capability_token", None
        cap = self._by_hash.get(_hash_token(token))
        if cap is None:
            return False, "unknown_capability_token", None
        if cap.revoked:
            return False, "capability_revoked", cap
        if cap.expires_at < time.time():
            return False, "capability_expired", cap
        if cap.executions_used >= cap.max_executions:
            return False, "capability_budget_exhausted", cap
        if cap.user_id != user_id:
            return False, "capability_user_mismatch", cap
        if cap.session_id and session_id and cap.session_id != session_id:
            return False, "capability_session_mismatch", cap
        if cap.tool_name != tool_name:
            return False, "capability_tool_mismatch", cap
        if cap.resource_scope != "*" and resource_scope not in ("", "*") \
                and resource_scope != cap.resource_scope \
                and not resource_scope.startswith(cap.resource_scope.rstrip("/") + "/"):
            return False, "capability_scope_mismatch", cap
        return True, "ok", cap

    def consume(self, cap: Capability) -> None:
        cap.executions_used += 1

    def revoke(self, capability_id: str) -> bool:
        cap = self._by_id.get(capability_id)
        if cap is None:
            return False
        cap.revoked = True
        return True

    def get(self, capability_id: str) -> Capability | None:
        return self._by_id.get(capability_id)

    def revoke_all(self) -> int:
        count = 0
        for cap in self._by_id.values():
            if not cap.revoked:
                cap.revoked = True
                count += 1
        return count

    def revoke_all_for_session(self, session_id: str) -> int:
        count = 0
        for cap in self._by_id.values():
            if cap.session_id == session_id and not cap.revoked:
                cap.revoked = True
                count += 1
        return count

    def revoke_all_for_user(self, user_id: str) -> int:
        count = 0
        for cap in self._by_id.values():
            if cap.user_id == user_id and not cap.revoked:
                cap.revoked = True
                count += 1
        return count

    def list_for_user(self, user_id: str) -> list[Capability]:
        return [c for c in self._by_id.values() if c.user_id == user_id]


capability_manager = CapabilityManager()
