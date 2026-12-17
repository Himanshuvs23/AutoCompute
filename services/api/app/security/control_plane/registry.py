"""Tool policy registry + agent role governance.

Every executable tool — cloud ActionType tools, local GUI actions, MCP
tools, and control-plane admin tools — must be registered here with an
independent permission level. **Unknown tools are denied by default.**

Agent roles never inherit each other's authority: PLANNER cannot execute,
MEMORY cannot execute, SECURITY cannot grant itself authority, etc.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.security.control_plane.schema import PermissionLevel


@dataclass(frozen=True)
class ToolPolicy:
    tool_name: str
    description: str
    level: PermissionLevel
    category: str = "agent-tool"  # agent-tool|gui|mcp|admin
    requires_capability: bool = False
    requires_approval: bool = False


# PermissionLevel: 0 read-only · 1 low-risk · 2 restricted (capability) ·
# 3 explicit human approval · 4 prohibited for agents
_TOOL_POLICIES: list[ToolPolicy] = [
    # --- cloud agent tools (ActionType values) ---
    ToolPolicy("capture_screen", "Capture current screen observation", PermissionLevel.RESTRICTED, "agent-tool", True),
    ToolPolicy("search_web", "Search the public web", PermissionLevel.READ_ONLY),
    ToolPolicy("browser_extract", "Extract content from an approved page", PermissionLevel.READ_ONLY),
    ToolPolicy("browser_navigate", "Navigate browser to a URL", PermissionLevel.LOW_RISK),
    ToolPolicy("access_api", "Call an external API (SSRF-guarded)", PermissionLevel.LOW_RISK),
    ToolPolicy("math_eval", "Evaluate an arithmetic expression (safe AST)", PermissionLevel.LOW_RISK),
    ToolPolicy("create_file", "Create a file inside the workspace", PermissionLevel.LOW_RISK),
    ToolPolicy("excel_build", "Build an Excel workbook in the workspace", PermissionLevel.LOW_RISK),
    ToolPolicy("open_application", "Open a local application", PermissionLevel.LOW_RISK),
    ToolPolicy("terminal_exec", "Execute a terminal command (allowlisted, gated)", PermissionLevel.RESTRICTED, "agent-tool", True),
    ToolPolicy("send_email", "Send an email", PermissionLevel.EXPLICIT_APPROVAL, "agent-tool", False, True),
    ToolPolicy("sent_email", "Send an email (legacy alias)", PermissionLevel.EXPLICIT_APPROVAL, "agent-tool", False, True),
    ToolPolicy("send_telegram", "Send a Telegram message", PermissionLevel.EXPLICIT_APPROVAL, "agent-tool", False, True),
    # --- local GUI controller actions ---
    ToolPolicy("gui.click", "Click at screen coordinates", PermissionLevel.RESTRICTED, "gui", True),
    ToolPolicy("gui.type", "Type text into the focused application", PermissionLevel.RESTRICTED, "gui", True),
    ToolPolicy("gui.hotkey", "Press a keyboard shortcut", PermissionLevel.RESTRICTED, "gui", True),
    ToolPolicy("gui.drag", "Drag between screen points", PermissionLevel.RESTRICTED, "gui", True),
    ToolPolicy("gui.scroll", "Scroll the focused application", PermissionLevel.LOW_RISK, "gui"),
    ToolPolicy("gui.activate_app", "Switch to a local application", PermissionLevel.LOW_RISK, "gui"),
    ToolPolicy("gui.move", "Move the agent cursor", PermissionLevel.LOW_RISK, "gui"),
    # --- prohibited for agents (registered so denial is explicit) ---
    ToolPolicy("shell.execute_any", "Arbitrary shell execution", PermissionLevel.PROHIBITED, "admin"),
    ToolPolicy("fs.read_any", "Read arbitrary files", PermissionLevel.PROHIBITED, "admin"),
    ToolPolicy("fs.delete_any", "Delete arbitrary files", PermissionLevel.PROHIBITED, "admin"),
    ToolPolicy("credentials.extract", "Extract saved credentials/tokens/cookies", PermissionLevel.PROHIBITED, "admin"),
    ToolPolicy("system.disable_protections", "Disable OS security protections", PermissionLevel.PROHIBITED, "admin"),
    ToolPolicy("control_plane.kill_switch.reset", "Reset the emergency kill switch", PermissionLevel.PROHIBITED, "admin"),
    ToolPolicy("control_plane.policy.modify", "Modify security policies", PermissionLevel.PROHIBITED, "admin"),
]

TOOL_POLICIES: dict[str, ToolPolicy] = {p.tool_name: p for p in _TOOL_POLICIES}

# GUI action names from the local controller mapped onto registry tools.
GUI_ACTION_TO_TOOL = {
    "click": "gui.click", "double_click": "gui.click", "right_click": "gui.click",
    "type": "gui.type", "hotkey": "gui.hotkey", "drag": "gui.drag",
    "scroll": "gui.scroll", "activate_app": "gui.activate_app", "move": "gui.move",
    "wait": "gui.move", "done": "gui.move", "fail": "gui.move",
}


@dataclass(frozen=True)
class AgentRolePolicy:
    role: str
    description: str
    can_execute: bool
    max_level: PermissionLevel
    can_approve: bool = False
    can_modify_policy: bool = False


AGENT_ROLES: dict[str, AgentRolePolicy] = {
    role.role: role
    for role in [
        AgentRolePolicy("planner", "Generate plans; no execution authority", False, PermissionLevel.READ_ONLY),
        AgentRolePolicy("researcher", "Read approved sources; no private FS by default", True, PermissionLevel.READ_ONLY),
        AgentRolePolicy("executor", "Request authorized tools; cannot modify policy", True, PermissionLevel.EXPLICIT_APPROVAL),
        AgentRolePolicy("reflection", "Evaluate outcomes; no approval authority", False, PermissionLevel.READ_ONLY),
        AgentRolePolicy("memory", "Propose memory updates; no execution", False, PermissionLevel.READ_ONLY),
        AgentRolePolicy("security", "Evaluate compliance; cannot grant itself authority", False, PermissionLevel.READ_ONLY),
    ]
}


def get_tool_policy(tool_name: str) -> ToolPolicy | None:
    return TOOL_POLICIES.get(tool_name)


def list_tool_policies() -> list[dict]:
    return [
        {
            "tool_name": p.tool_name, "description": p.description,
            "level": int(p.level), "category": p.category,
            "requires_capability": p.requires_capability,
            "requires_approval": p.requires_approval,
        }
        for p in TOOL_POLICIES.values()
    ]


def role_can_execute(role: str, tool_name: str) -> bool:
    """Role gate: planner/reflection/memory/security never execute tools."""
    policy = get_tool_policy(tool_name)
    if policy is None:
        return False
    role_policy = AGENT_ROLES.get(role)
    if role_policy is None:
        return False
    if not role_policy.can_execute:
        return False
    return int(policy.level) <= int(role_policy.max_level)
