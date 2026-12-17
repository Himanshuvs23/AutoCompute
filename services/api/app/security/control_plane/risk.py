"""Deterministic risk assessment (never LLM-decided).

Combines the existing tiered policy decision with context signals.
Unknown/ambiguous operations escalate, never silently pass.
"""

from __future__ import annotations

from autocompute_protocol.messages import ActionType

from app.security.control_plane.schema import PermissionLevel, RiskLevel
from app.security.policy import RiskTier
from app.security.policy import classify_action as _classify


def risk_from_tier(tier: RiskTier) -> RiskLevel:
    return {
        RiskTier.TIER_0_READ: RiskLevel.LOW,
        RiskTier.TIER_1_LOCAL: RiskLevel.LOW,
        RiskTier.TIER_2_CONFIRM: RiskLevel.HIGH,
        RiskTier.TIER_3_BLOCK: RiskLevel.PROHIBITED,
    }[tier]


def risk_from_level(level: PermissionLevel) -> RiskLevel:
    return {
        PermissionLevel.READ_ONLY: RiskLevel.LOW,
        PermissionLevel.LOW_RISK: RiskLevel.LOW,
        PermissionLevel.RESTRICTED: RiskLevel.MEDIUM,
        PermissionLevel.EXPLICIT_APPROVAL: RiskLevel.HIGH,
        PermissionLevel.PROHIBITED: RiskLevel.PROHIBITED,
    }[level]


def assess_action_tier(
    action: ActionType,
    args: dict,
    *,
    workspace_root: str = "~/AIWorkspace",
    safety: dict | None = None,
) -> tuple[RiskTier, RiskLevel, list[str]]:
    decision = _classify(action, args, workspace_root=workspace_root, safety=safety)
    return decision.tier, risk_from_tier(decision.tier), list(decision.reasons)
