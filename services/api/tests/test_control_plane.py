"""AI Agent Control Plane tests: gateway, capabilities, approvals, kill switch, API."""

import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.control_plane.approvals import ApprovalManager
from app.security.control_plane.audit import AuditLogger
from app.security.control_plane.autonomy import AutonomyController, AutonomyMode
from app.security.control_plane.capabilities import CapabilityManager
from app.security.control_plane.filesystem import check_file_operation
from app.security.control_plane.gateway import ToolGateway
from app.security.control_plane.mcp import McpSecurityManager
from app.security.control_plane.schema import (
    AgentContext,
    PermissionLevel,
    RiskLevel,
    SessionContext,
    UserContext,
)


def _ctx(user="u1", agent="agent:executor", role="executor", session="s1", task="t1"):
    return (UserContext(user_id=user, session_id=session),
            AgentContext(agent_id=agent, role=role),
            SessionContext(session_id=session, task_id=task))


def _gateway():
    return ToolGateway()


# ---------------------------------------------------------------------------
def test_unknown_tool_denied_by_default():
    user, agent, session = _ctx()
    result = _gateway().evaluate(user, agent, session, "totally.unknown.tool", {})
    assert result.decision.value == "deny"
    assert any("unknown_tool" in r for r in result.reasons)


def test_prohibited_tool_denied():
    user, agent, session = _ctx()
    result = _gateway().evaluate(user, agent, session, "shell.execute_any", {"command": "ls"})
    assert result.decision.value == "deny"
    assert result.risk == RiskLevel.PROHIBITED


def test_planner_role_cannot_execute():
    user, agent, session = _ctx(role="planner", agent="agent:planner")
    result = _gateway().evaluate(user, agent, session, "search_web", {"query": "news"})
    assert result.decision.value == "deny"
    assert any("role_cannot_execute" in r for r in result.reasons)


def test_low_risk_tool_allowed_for_executor():
    user, agent, session = _ctx(task="t-allow-1")
    result = _gateway().evaluate(user, agent, session, "math_eval", {"expression": "1+1"})
    assert result.decision.value == "allow"


def test_sudo_terminal_denied_at_gateway():
    user, agent, session = _ctx(task="t-sudo")
    result = _gateway().evaluate(user, agent, session, "terminal_exec", {"command": "sudo ls"})
    assert result.decision.value == "deny"


def test_capability_scope_budget_and_revoke():
    mgr = CapabilityManager()
    token, cap = mgr.issue(user_id="u1", session_id="s1", tool_name="gui.click",
                           max_executions=1, ttl_seconds=60)
    ok, reason, _ = mgr.validate(token, user_id="u1", session_id="s1", tool_name="gui.click")
    assert ok, reason
    mgr.consume(cap)
    ok2, reason2, _ = mgr.validate(token, user_id="u1", session_id="s1", tool_name="gui.click")
    assert not ok2 and reason2 == "capability_budget_exhausted"

    token2, cap2 = mgr.issue(user_id="u1", session_id="s1", tool_name="gui.click", ttl_seconds=60)
    mgr.revoke(cap2.capability_id)
    ok3, reason3, _ = mgr.validate(token2, user_id="u1", session_id="s1", tool_name="gui.click")
    assert not ok3 and reason3 == "capability_revoked"

    token3, _cap3 = mgr.issue(user_id="u1", session_id="s1", tool_name="gui.click",
                              resource_scope="~/AIWorkspace", ttl_seconds=60)
    ok4, reason4, _ = mgr.validate(token3, user_id="u1", session_id="s1", tool_name="gui.click",
                                   resource_scope="/etc/passwd")
    assert not ok4 and reason4 == "capability_scope_mismatch"


def test_capability_expiry():
    mgr = CapabilityManager()
    token, _cap = mgr.issue(user_id="u1", session_id="s1", tool_name="gui.click", ttl_seconds=0.05)
    time.sleep(0.08)
    ok, reason, _ = mgr.validate(token, user_id="u1", session_id="s1", tool_name="gui.click")
    assert not ok and reason == "capability_expired"


def test_restricted_tool_requires_capability_via_gateway():
    user, agent, session = _ctx(task="t-cap")
    gw = _gateway()
    denied = gw.evaluate(user, agent, session, "gui.click", {"x": 1, "y": 1})
    assert denied.decision.value == "require_additional_scope"
    token, _cap = gw.capabilities.issue(user_id="u1", session_id="s1", tool_name="gui.click",
                                        ttl_seconds=300)
    allowed = gw.evaluate(user, agent, session, "gui.click", {"x": 1, "y": 1},
                          capability_token=token)
    assert allowed.decision.value == "allow"


def test_approval_binding_tamper_and_single_use():
    mgr = ApprovalManager()
    args = {"recipient": "hr@example.com", "subject": "hi"}
    record = mgr.create_request(user_id="u1", session_id="s1", agent_id="agent:executor",
                                tool_name="send_email", operation="send_email", arguments=args)
    token, approved = mgr.approve(record.approval_id, user_id="u1")
    assert token and approved is not None and approved.status == "approved"

    tampered = {"recipient": "attacker@evil.example", "subject": "hi"}
    ok, reason, _ = mgr.peek_grant(token, user_id="u1", session_id="s1",
                                   tool_name="send_email", arguments=tampered)
    assert not ok and reason == "approval_args_tampered"

    ok, reason, _ = mgr.consume_grant(token, user_id="u1", session_id="s1",
                                      tool_name="send_email", arguments=args)
    assert ok, reason
    ok2, reason2, _ = mgr.consume_grant(token, user_id="u1", session_id="s1",
                                        tool_name="send_email", arguments=args)
    assert not ok2 and reason2 == "approval_already_used"


def test_gateway_email_flow_approval_then_execute_once():
    user, agent, session = _ctx(task="t-email-gw")
    gw = _gateway()
    executed: list[dict] = []
    args = {"recipient": "hr@example.com", "subject": "hi", "message_body": "hello"}
    first = gw.authorize_and_execute(user, agent, session, "send_email", args,
                                     executor=lambda a: executed.append(a) or {"sent": True})
    assert first.decision.value == "require_approval" and first.approval_id
    assert executed == []

    token, _approved = gw.approvals.approve(first.approval_id, user_id="u1")
    assert token
    second = gw.authorize_and_execute(user, agent, session, "send_email", args,
                                      approval_token=token,
                                      executor=lambda a: executed.append(a) or {"sent": True})
    assert second.decision.value == "allow" and second.executed
    assert executed == [args]
    assert second.audit_event_id

    third = gw.authorize_and_execute(user, agent, session, "send_email", args,
                                     approval_token=token,
                                     executor=lambda a: executed.append(a) or {"sent": True})
    assert third.decision.value == "require_approval"
    assert executed == [args]  # not executed twice with the burned token


def test_secret_in_outbound_args_denied():
    user, agent, session = _ctx(task="t-dlp")
    result = _gateway().evaluate(
        user, agent, session, "access_api",
        {"endpoint": "https://example.com/x", "params": {"method": "POST"},
         "note": "api_key sk-1234567890abcdef"})
    assert result.decision.value == "deny"
    assert any("dlp_secret_blocked" in r for r in result.reasons)


def test_kill_switch_blocks_and_revokes_and_agent_cannot_reset():
    from app.security.control_plane.killswitch import kill_switch as global_ks

    with pytest.raises(PermissionError):
        global_ks.trip(actor_id="agent:executor", reason="trying to stop myself")
    with pytest.raises(PermissionError):
        global_ks.reset(actor_id="agent:planner")

    gw = ToolGateway()
    _token, cap = gw.capabilities.issue(user_id="u1", session_id="s1",
                                        tool_name="gui.click", ttl_seconds=300)
    global_ks.trip(actor_id="u1", reason="test emergency")
    try:
        assert cap.revoked is True  # trip callback revokes all capability tokens
        user, agent, session = _ctx(task="t-ks")
        blocked = gw.evaluate(user, agent, session, "math_eval", {"expression": "1+1"})
        assert blocked.decision.value == "blocked_by_global_policy"
    finally:
        global_ks.reset(actor_id="u1")
    user, agent, session = _ctx(task="t-ks2")
    assert gw.evaluate(user, agent, session, "math_eval", {"expression": "1+1"}).decision.value == "allow"


def test_audit_chain_tamper_evidence():
    logger = AuditLogger()
    logger.record(user_id="u1", session_id="s1", agent_id="a", tool_id="math_eval",
                  operation="math_eval", decision="allow")
    logger.record(user_id="u1", session_id="s1", agent_id="a", tool_id="send_email",
                  operation="send_email", decision="deny", failure_reason="no approval")
    assert logger.verify_chain() is True
    object.__setattr__(logger._events[0], "decision", "deny")  # simulate tampering attempt
    # tamper a field covered by the hash: decision is part of payload
    assert logger.verify_chain() is False


def test_autonomy_budgets_and_repeated_action_breaker():
    controller = AutonomyController()
    controller.begin_task("task-x", agent_id="agent:executor")
    args = {"expression": "1+1"}
    for _ in range(3):
        ok, _reason = controller.check("task-x", tool_name="math_eval", arguments=args,
                                       mode=AutonomyMode.SUPERVISED)
        assert ok
        controller.record("task-x", "math_eval", args)
    ok, reason = controller.check("task-x", tool_name="math_eval", arguments=args,
                                  mode=AutonomyMode.SUPERVISED)
    assert not ok and reason == "repeated_action_circuit_breaker"
    ok, reason = controller.check("task-x", tool_name="math_eval", arguments=args,
                                  mode=AutonomyMode.DISABLED)
    assert not ok and reason == "autonomy_disabled"


def test_filesystem_guard_traversal_symlink_and_delete(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    link = workspace / "link.txt"
    link.symlink_to(outside)

    ok, reason = check_file_operation("read", str(link), [str(workspace)])
    assert not ok and reason == "outside_allowed_roots"
    ok, _r = check_file_operation("read", "../outside.txt", [str(workspace)])
    assert not ok
    ok, reason = check_file_operation("delete", str(workspace / "a.txt"), [str(workspace)])
    assert not ok and reason == "permanent_delete_blocked_trash_only"
    ok, _r = check_file_operation("write", str(workspace / "ok.txt"), [str(workspace)])
    assert ok


def test_mcp_governance_deny_by_default_and_revoke():
    mgr = McpSecurityManager()
    with pytest.raises(ValueError):
        mgr.register(name="x", publisher="", source="https://example.com")
    server = mgr.register(name="fs", publisher="acme", source="https://acme.example/mcp",
                          transport="stdio", endpoint="npx acme-fs",
                          tools=[{"tool_name": "read_file", "level": 2}])
    ok, reason, _ = mgr.authorize_tool(server.server_id, "read_file")
    assert not ok and reason == "mcp_not_consented_or_revoked"
    mgr.grant_consent(server.server_id)
    ok, _r, tool = mgr.authorize_tool(server.server_id, "read_file")
    assert ok and tool is not None and tool.level == PermissionLevel.RESTRICTED
    mgr.revoke(server.server_id)
    ok, reason, _ = mgr.authorize_tool(server.server_id, "read_file")
    assert not ok and reason == "mcp_not_consented_or_revoked"
    ok, reason, _ = mgr.authorize_tool(server.server_id, "unknown_tool")
    assert not ok


def _headers(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={
        "email": "demo@autocompute.local", "password": "demo-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_control_plane_api_end_to_end():
    with TestClient(create_app()) as client:
        headers = _headers(client)
        status = client.get("/control-plane/status", headers=headers)
        assert status.status_code == 200, status.text
        assert status.json()["audit_chain_valid"] is True

        issued = client.post("/control-plane/capabilities", headers=headers, json={
            "tool_name": "gui.click", "max_executions": 2, "ttl_minutes": 5})
        assert issued.status_code == 201, issued.text
        token = issued.json()["capability_token"]
        cap_id = issued.json()["capability"]["capability_id"]

        allowed = client.post("/control-plane/authorize", headers=headers, json={
            "tool_name": "gui.click", "arguments": {"x": 1, "y": 2},
            "capability_token": token})
        assert allowed.json()["decision"] == "allow", allowed.text

        email_args = {"recipient": "hr@example.com", "subject": "hi", "message_body": "hello"}
        denied = client.post("/control-plane/authorize", headers=headers, json={
            "tool_name": "send_email", "arguments": email_args})
        assert denied.json()["decision"] == "require_approval", denied.text
        approval_id = denied.json()["approval_id"]
        assert approval_id

        approved = client.post(f"/control-plane/approvals/{approval_id}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        grant = approved.json()["approval_token"]

        ok = client.post("/control-plane/authorize", headers=headers, json={
            "tool_name": "send_email", "arguments": email_args, "approval_token": grant})
        assert ok.json()["decision"] == "allow", ok.text

        reused = client.post("/control-plane/authorize", headers=headers, json={
            "tool_name": "send_email", "arguments": email_args, "approval_token": grant})
        assert reused.json()["decision"] == "require_approval"

        audit = client.get("/control-plane/audit", headers=headers)
        assert audit.json()["chain_valid"] is True
        assert audit.json()["events"]

        assert client.delete(f"/control-plane/capabilities/{cap_id}", headers=headers).status_code == 200

        tripped = client.post("/control-plane/kill-switch", headers=headers,
                              json={"reason": "test drill"})
        assert tripped.json()["active"] is True
        try:
            blocked = client.post("/control-plane/authorize", headers=headers, json={
                "tool_name": "math_eval", "arguments": {"expression": "1+1"}})
            assert blocked.json()["decision"] == "blocked_by_global_policy"
        finally:
            client.post("/control-plane/kill-switch/reset", headers=headers)
