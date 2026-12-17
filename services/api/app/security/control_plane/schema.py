"""Typed schemas for the AI Agent Control Plane.

Principle: the LLM/agent proposes; this layer decides. Nothing here is
reachable from model output — approvals and tokens are minted only by
authenticated user actions through the API.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum


class Decision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"
    REQUIRE_ADDITIONAL_SCOPE = "require_additional_scope"
    BLOCKED_BY_GLOBAL_POLICY = "blocked_by_global_policy"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
    PROHIBITED = "prohibited"


class PermissionLevel(int, Enum):
    """Least-privilege levels 0-4 (docs/constitution.md alignment)."""

    READ_ONLY = 0
    LOW_RISK = 1
    RESTRICTED = 2
    EXPLICIT_APPROVAL = 3
    PROHIBITED = 4


@dataclass(frozen=True)
class UserContext:
    user_id: str
    session_id: str = ""


@dataclass(frozen=True)
class AgentContext:
    agent_id: str
    role: str = "executor"  # planner|researcher|executor|reflection|memory|security


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    task_id: str = ""


@dataclass
class Capability:
    """Short-lived, scoped, revocable capability token record.

    Only the SHA-256 hash of the bearer token is stored.
    """

    capability_id: str
    token_hash: str
    user_id: str
    session_id: str
    tool_name: str
    description: str = ""
    risk: RiskLevel = RiskLevel.LOW
    required_permission: PermissionLevel = PermissionLevel.LOW_RISK
    resource_scope: str = "*"
    allowed_operations: tuple[str, ...] = ("execute",)
    allowed_destinations: tuple[str, ...] = ()
    approval_requirement: str = "none"  # none|once|always
    max_executions: int = 10
    executions_used: int = 0
    expires_at: float = 0.0
    revoked: bool = False
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "capability_id": self.capability_id, "user_id": self.user_id,
            "session_id": self.session_id, "tool_name": self.tool_name,
            "description": self.description, "risk": self.risk.value,
            "required_permission": int(self.required_permission),
            "resource_scope": self.resource_scope,
            "allowed_operations": list(self.allowed_operations),
            "allowed_destinations": list(self.allowed_destinations),
            "approval_requirement": self.approval_requirement,
            "max_executions": self.max_executions,
            "executions_used": self.executions_used,
            "expires_at": self.expires_at, "revoked": self.revoked,
            "created_at": self.created_at,
        }


@dataclass
class ApprovalRecord:
    """User approval bound to the exact operation + arguments hash."""

    approval_id: str
    user_id: str
    session_id: str
    agent_id: str
    tool_name: str
    operation: str
    args_hash: str
    target_resource: str = ""
    destination: str = ""
    data_summary: str = ""
    risk: RiskLevel = RiskLevel.HIGH
    reversibility: str = "irreversible"
    reason: str = ""
    status: str = "pending"  # pending|approved|denied|cancelled|consumed|expired
    grant_token_hash: str | None = None
    expires_at: float = 0.0
    created_at: float = field(default_factory=time.time)
    resolved_at: float | None = None

    def to_dict(self) -> dict:
        return {
            "approval_id": self.approval_id, "user_id": self.user_id,
            "session_id": self.session_id, "agent_id": self.agent_id,
            "tool_name": self.tool_name, "operation": self.operation,
            "args_hash": self.args_hash, "target_resource": self.target_resource,
            "destination": self.destination, "data_summary": self.data_summary,
            "risk": self.risk.value, "reversibility": self.reversibility,
            "reason": self.reason, "status": self.status,
            "expires_at": self.expires_at, "created_at": self.created_at,
            "resolved_at": self.resolved_at,
        }


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"
