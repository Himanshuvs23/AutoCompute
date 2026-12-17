"""Tool Authorization Gateway — the single choke point for agent tools.

Every agent-initiated operation must pass through here (or, for the
cloud LangGraph path, through `evaluate_tool_request`, which applies the
same deterministic checks before the existing approval interrupt).

Sequence: schema/tool resolve → kill switch → role gate → autonomy mode →
registry/policy (incl. cloud tier engine for ActionType tools) → risk →
capability token → DLP scan → filesystem/network guards → approval →
budget → restricted executor → audit. Unknown tools, invalid tokens and
evaluator exceptions all DENY.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from autocompute_protocol.messages import ActionType

from app.security.control_plane.approvals import approval_manager
from app.security.control_plane.audit import audit_logger
from app.security.control_plane.autonomy import AutonomyMode, autonomy_controller
from app.security.control_plane.capabilities import capability_manager
from app.security.control_plane.dataprotection import scan_outbound
from app.security.control_plane.filesystem import check_file_operation
from app.security.control_plane.killswitch import kill_switch
from app.security.control_plane.mcp import mcp_manager
from app.security.control_plane.network import validate_outbound_url
from app.security.control_plane.output_validator import validate_output
from app.security.control_plane.registry import (
    GUI_ACTION_TO_TOOL,
    get_tool_policy,
    role_can_execute,
)
from app.security.control_plane.risk import assess_action_tier, risk_from_level
from app.security.control_plane.schema import (
    AgentContext,
    Decision,
    PermissionLevel,
    RiskLevel,
    SessionContext,
    UserContext,
)
from app.security.policy import RiskTier
from app.security.redaction import redact_text

log = logging.getLogger("autocompute.control_plane.gateway")


@dataclass
class GatewayResult:
    decision: Decision
    risk: RiskLevel = RiskLevel.LOW
    reasons: list[str] = field(default_factory=list)
    executed: bool = False
    output: object = None
    approval_id: str = ""
    audit_event_id: str = ""

    def to_dict(self) -> dict:
        return {
            "decision": self.decision.value, "risk": self.risk.value,
            "reasons": self.reasons, "executed": self.executed,
            "output_redacted": redact_text(str(self.output)).text[:500] if self.output is not None else None,
            "approval_id": self.approval_id, "audit_event_id": self.audit_event_id,
        }


class ToolGateway:
    def __init__(self) -> None:
        self.capabilities = capability_manager
        self.approvals = approval_manager
        self.autonomy = autonomy_controller
        self.audit = audit_logger
        self.kill_switch = kill_switch

    # ------------------------------------------------------------------
    def _resolve_tool(self, tool_name: str, user_id: str = ""):
        """Return (registry_name, policy) or (None, None). Handles GUI action
        names and `mcp:<server_id>:<tool>` names."""
        if tool_name in GUI_ACTION_TO_TOOL:
            registry_name = GUI_ACTION_TO_TOOL[tool_name]
            return registry_name, get_tool_policy(registry_name)
        if tool_name.startswith("mcp:"):
            parts = tool_name.split(":", 2)
            if len(parts) == 3:
                server = mcp_manager.get_server(parts[1])
                if server is not None and server.user_id not in ("", user_id):
                    return tool_name, None  # cross-user MCP access denied
                _ok, _reason, tool_policy = mcp_manager.authorize_tool(parts[1], parts[2])
                if tool_policy is not None:
                    from app.security.control_plane.registry import ToolPolicy

                    return tool_name, ToolPolicy(
                        tool_name=tool_name,
                        description=tool_policy.description or f"MCP tool {parts[2]}",
                        level=tool_policy.level, category="mcp",
                        requires_capability=tool_policy.level == PermissionLevel.RESTRICTED,
                        requires_approval=tool_policy.level == PermissionLevel.EXPLICIT_APPROVAL,
                    )
            return tool_name, None
        return tool_name, get_tool_policy(tool_name)

    def evaluate(
        self,
        user: UserContext,
        agent: AgentContext,
        session: SessionContext,
        tool_name: str,
        arguments: dict,
        *,
        capability_token: str | None = None,
        approval_token: str | None = None,
        autonomy_mode: AutonomyMode = AutonomyMode.SUPERVISED,
        workspace_root: str = "~/AIWorkspace",
        safety: dict | None = None,
        resource_scope: str = "",
        destination: str = "",
        create_approval: bool = False,
    ) -> GatewayResult:
        try:
            return self._evaluate_inner(
                user, agent, session, tool_name, arguments or {},
                capability_token=capability_token, approval_token=approval_token,
                autonomy_mode=autonomy_mode, workspace_root=workspace_root,
                safety=safety, resource_scope=resource_scope,
                destination=destination, create_approval=create_approval,
            )
        except Exception as exc:  # noqa: BLE001 - evaluator failure must DENY
            log.warning("gateway evaluation failed (deny-by-default): %s", exc)
            return GatewayResult(Decision.DENY, RiskLevel.CRITICAL,
                                 [f"evaluator_failure:{type(exc).__name__}"])

    def _evaluate_inner(self, user, agent, session, tool_name, arguments, *,
                        capability_token, approval_token, autonomy_mode,
                        workspace_root, safety, resource_scope, destination,
                        create_approval) -> GatewayResult:
        reasons: list[str] = []
        registry_name, policy = self._resolve_tool(tool_name, user.user_id)
        if policy is None:
            return GatewayResult(Decision.DENY, RiskLevel.CRITICAL,
                                 [f"unknown_tool:{tool_name}"])
        risk = risk_from_level(policy.level)

        # Kill switch (outside LLM reach)
        if self.kill_switch.blocks(agent.agent_id, session.task_id):
            return GatewayResult(Decision.BLOCKED_BY_GLOBAL_POLICY, RiskLevel.CRITICAL,
                                 ["kill_switch_active"])

        # Role gate (planner/reflection/memory/security cannot execute)
        if not role_can_execute(agent.role, registry_name):
            # MCP registry names bypass role table lookup by design above;
            # executor/researcher roles still checked against max level here:
            from app.security.control_plane.registry import AGENT_ROLES

            role_policy = AGENT_ROLES.get(agent.role)
            if role_policy is None or not role_policy.can_execute \
                    or int(policy.level) > int(role_policy.max_level):
                return GatewayResult(Decision.DENY, risk,
                                     [f"role_cannot_execute:{agent.role}:{tool_name}"])

        # Autonomy mode
        if autonomy_mode == AutonomyMode.DISABLED:
            return GatewayResult(Decision.DENY, RiskLevel.CRITICAL, ["autonomy_disabled"])
        if autonomy_mode == AutonomyMode.MANUAL and policy.level != PermissionLevel.READ_ONLY:
            return self._require_approval(user, agent, session, tool_name, arguments,
                                          risk, ["manual_mode"], destination, create_approval)

        # Prohibited tools
        if policy.level == PermissionLevel.PROHIBITED:
            return GatewayResult(Decision.DENY, RiskLevel.PROHIBITED,
                                 [f"prohibited_tool:{tool_name}"])

        # DLP: secrets must never leave to external destinations
        dest = destination or str(arguments.get("url") or arguments.get("endpoint")
                                  or arguments.get("recipient") or "")
        blob = " ".join(str(v) for v in arguments.values() if isinstance(v, str))
        dlp_ok, dlp_level, dlp_findings = scan_outbound(blob, destination=dest)
        if not dlp_ok:
            if dlp_level.name == "SECRET":
                return GatewayResult(Decision.DENY, RiskLevel.CRITICAL,
                                     [f"dlp_secret_blocked:{','.join(dlp_findings)}"])
            return self._require_approval(user, agent, session, tool_name, arguments,
                                          RiskLevel.HIGH,
                                          [f"dlp_confidential:{','.join(dlp_findings)}"],
                                          destination, create_approval,
                                          approval_token=approval_token)

        # Existing deterministic tier engine for cloud ActionType tools
        try:
            action = ActionType(tool_name)
        except ValueError:
            action = None
        if action is not None:
            tier, tier_risk, tier_reasons = assess_action_tier(
                action, arguments, workspace_root=workspace_root, safety=safety)
            risk = max(risk, tier_risk) if tier_risk != RiskLevel.PROHIBITED else tier_risk
            reasons.extend(tier_reasons)
            if tier == RiskTier.TIER_3_BLOCK:
                return GatewayResult(Decision.DENY, RiskLevel.PROHIBITED, reasons)
            if tier == RiskTier.TIER_2_CONFIRM:
                return self._require_approval(user, agent, session, tool_name, arguments,
                                              RiskLevel.HIGH, reasons, destination, create_approval,
                                              approval_token=approval_token)

        # Filesystem guard for workspace file creation
        if tool_name == "create_file":
            ok, why = check_file_operation(
                "write", str(arguments.get("path") or ""), [workspace_root])
            if not ok:
                return GatewayResult(Decision.DENY, RiskLevel.HIGH, [f"filesystem:{why}"])

        # Network guard for URL-bearing tools
        url = str(arguments.get("url") or arguments.get("endpoint") or "")
        if url and tool_name in {"access_api", "browser_navigate"}:
            ok_url, why = validate_outbound_url(url)
            if not ok_url:
                return GatewayResult(Decision.DENY, RiskLevel.HIGH, [f"network:{why}"])

        # Output safety for shell text
        if tool_name == "terminal_exec":
            verdict = validate_output("shell", str(arguments.get("command") or ""))
            if not verdict["ok"]:
                return GatewayResult(Decision.DENY, RiskLevel.CRITICAL, verdict["findings"])

        # Capability gate (restricted tools)
        if policy.requires_capability:
            ok_cap, cap_reason, _cap = self.capabilities.validate(
                capability_token, user_id=user.user_id,
                session_id=session.session_id, tool_name=registry_name,
                resource_scope=resource_scope or "*")
            if not ok_cap:
                return GatewayResult(Decision.REQUIRE_ADDITIONAL_SCOPE, risk,
                                     [f"capability:{cap_reason}"])

        # Explicit-approval level tools
        if policy.level == PermissionLevel.EXPLICIT_APPROVAL or policy.requires_approval:
            return self._require_approval(user, agent, session, tool_name, arguments,
                                          risk, reasons, destination, create_approval,
                                          approval_token=approval_token)

        # Autonomy budgets (steps/tool-calls/time/repeat breaker)
        task_key = session.task_id or session.session_id or "default"
        budget_ok, budget_reason = self.autonomy.check(
            task_key, tool_name=registry_name, arguments=arguments, mode=autonomy_mode)
        if not budget_ok:
            return GatewayResult(Decision.DENY, RiskLevel.HIGH, [f"budget:{budget_reason}"])

        if autonomy_mode == AutonomyMode.RESTRICTED_AUTONOMOUS \
                and policy.level >= PermissionLevel.RESTRICTED and not policy.requires_capability:
            return self._require_approval(user, agent, session, tool_name, arguments,
                                          risk, ["restricted_mode_needs_authorization"],
                                          destination, create_approval,
                                          approval_token=approval_token)

        return GatewayResult(Decision.ALLOW, risk, reasons)

    def _require_approval(self, user, agent, session, tool_name, arguments, risk,
                          reasons, destination, create_approval,
                          approval_token: str | None = None) -> GatewayResult:
        if approval_token:
            ok, reason, _record = self.approvals.peek_grant(
                approval_token, user_id=user.user_id,
                session_id=session.session_id, tool_name=tool_name,
                arguments=arguments)
            if ok:
                return GatewayResult(Decision.ALLOW, risk, [*reasons, "approval_grant_valid"])
            reasons = [*reasons, f"approval_invalid:{reason}"]
        approval_id = ""
        if create_approval:
            record = self.approvals.create_request(
                user_id=user.user_id, session_id=session.session_id,
                agent_id=agent.agent_id, tool_name=tool_name,
                operation=tool_name, arguments=arguments,
                destination=destination, risk=risk,
                reason=",".join(reasons) or "sensitive_action_requires_approval",
            )
            approval_id = record.approval_id
        return GatewayResult(Decision.REQUIRE_APPROVAL, risk, reasons, approval_id=approval_id)

    # ------------------------------------------------------------------
    def authorize_and_execute(
        self,
        user: UserContext,
        agent: AgentContext,
        session: SessionContext,
        tool_name: str,
        arguments: dict,
        *,
        capability_token: str | None = None,
        approval_token: str | None = None,
        autonomy_mode: AutonomyMode = AutonomyMode.SUPERVISED,
        workspace_root: str = "~/AIWorkspace",
        safety: dict | None = None,
        resource_scope: str = "",
        destination: str = "",
        executor=None,
    ) -> GatewayResult:
        result = self.evaluate(
            user, agent, session, tool_name, arguments or {},
            capability_token=capability_token, approval_token=approval_token,
            autonomy_mode=autonomy_mode, workspace_root=workspace_root,
            safety=safety, resource_scope=resource_scope,
            destination=destination, create_approval=True,
        )
        task_key = session.task_id or session.session_id or "default"
        execution_result = ""
        failure_reason = ""
        if result.decision != Decision.ALLOW:
            failure_reason = ",".join(result.reasons)
            event = self.audit.record(
                user_id=user.user_id, session_id=session.session_id,
                agent_id=agent.agent_id, tool_id=tool_name, operation=tool_name,
                resource_scope=resource_scope, risk=result.risk.value,
                decision=result.decision.value, approval_ref=result.approval_id,
                execution_result="not_executed", failure_reason=failure_reason)
            result.audit_event_id = event.event_id
            return result

        # Burn single-use credentials BEFORE execution.
        registry_name, _policy = self._resolve_tool(tool_name, user.user_id)
        if capability_token:
            ok_cap, _r, cap = self.capabilities.validate(
                capability_token, user_id=user.user_id,
                session_id=session.session_id, tool_name=registry_name,
                resource_scope=resource_scope or "*")
            if ok_cap and cap is not None:
                self.capabilities.consume(cap)
        if approval_token:
            self.approvals.consume_grant(
                approval_token, user_id=user.user_id,
                session_id=session.session_id, tool_name=tool_name,
                arguments=arguments or {})

        try:
            if executor is None:
                result.output = {"note": "dry_authorization_only:no_executor_bound"}
                execution_result = "authorized_no_executor"
            else:
                result.output = executor(arguments or {})
                execution_result = "ok"
            result.executed = executor is not None
            self.autonomy.record(task_key, registry_name, arguments or {})
        except Exception as exc:  # noqa: BLE001
            failure_reason = f"executor_error:{type(exc).__name__}"
            execution_result = "failed"

        event = self.audit.record(
            user_id=user.user_id, session_id=session.session_id,
            agent_id=agent.agent_id, tool_id=tool_name, operation=tool_name,
            resource_scope=resource_scope, risk=result.risk.value,
            decision=result.decision.value, approval_ref=result.approval_id,
            execution_result=execution_result, failure_reason=failure_reason)
        result.audit_event_id = event.event_id
        return result


gateway = ToolGateway()

# Kill-switch trip revokes every capability token (registered once).
try:
    kill_switch.on_trip(lambda scope, reason: capability_manager.revoke_all())
except Exception:
    log.debug("kill-switch callback registration failed", exc_info=True)


def evaluate_tool_request(
    *,
    user_id: str,
    task_id: str,
    tool_name: str,
    arguments: dict,
    agent_role: str = "executor",
    agent_id: str = "agent:executor",
    session_id: str = "",
    workspace_root: str = "~/AIWorkspace",
    safety: dict | None = None,
) -> GatewayResult:
    """Dry evaluation used by the LangGraph policy guard (no execution,
    no approval-record creation — the graph's interrupt flow owns that)."""
    return gateway.evaluate(
        UserContext(user_id=user_id, session_id=session_id or task_id),
        AgentContext(agent_id=agent_id, role=agent_role),
        SessionContext(session_id=session_id or task_id, task_id=task_id),
        tool_name, arguments,
        workspace_root=workspace_root, safety=safety,
        create_approval=False,
    )
