"""AI Agent Control Plane — independent authorization for every agent tool.

The LLM proposes; this package decides. See docs/security-architecture.md.
"""

from app.security.control_plane.approvals import approval_manager
from app.security.control_plane.audit import POLICY_VERSION, audit_logger
from app.security.control_plane.autonomy import (
    AutonomyBudgets,
    AutonomyController,
    AutonomyMode,
    autonomy_controller,
)
from app.security.control_plane.capabilities import capability_manager
from app.security.control_plane.gateway import ToolGateway, evaluate_tool_request, gateway
from app.security.control_plane.killswitch import kill_switch
from app.security.control_plane.mcp import mcp_manager
from app.security.control_plane.schema import (
    AgentContext,
    Decision,
    PermissionLevel,
    RiskLevel,
    SessionContext,
    UserContext,
)

__all__ = [
    "POLICY_VERSION",
    "AgentContext",
    "AutonomyBudgets",
    "AutonomyController",
    "AutonomyMode",
    "Decision",
    "PermissionLevel",
    "RiskLevel",
    "SessionContext",
    "ToolGateway",
    "UserContext",
    "approval_manager",
    "audit_logger",
    "autonomy_controller",
    "capability_manager",
    "evaluate_tool_request",
    "gateway",
    "kill_switch",
    "mcp_manager",
]
