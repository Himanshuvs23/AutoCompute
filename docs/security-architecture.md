# Security Architecture — AI Agent Control Plane

Implementation map for the AO Browser / AutoCompute control-plane spec.
Principle: **the agent proposes, the Control Plane decides** — enforced in
executable code at three independent layers, never by prompts.

## Layers (as implemented)

| Layer | Where | Enforcement |
|---|---|---|
| Cloud policy engine | `services/api/app/security/policy.py` | 4-tier classify, SSRF, protected paths, constitutional locks |
| Control Plane | `services/api/app/security/control_plane/` | Gateway, capabilities, approvals, risk, autonomy, audit chain, kill switch, DLP, filesystem/network/MCP/output guards, injection defence |
| LangGraph guard | `services/api/app/agent/graph.py` (`policy_guard_node`) | Gateway evaluation → existing `interrupt()` approval flow; gateway DENY/BLOCKED aborts the run |
| Local controller | `apps/local-controller/python/.../policy.py` + `loop.py` | Secure-field & financial gating, confirmer (default deny), injection abort, budgets |
| Native helpers | Swift `Security.swift` / C# `SecurityService.cs` | Sensitive-app capture blocks, secure AX values omitted, Keychain/DPAPI, Touch ID/Windows Hello |

## Module map (spec § → code)

| Spec | Module | Status |
|---|---|---|
| Policy engine (§5) | `control_plane/registry.py`, `risk.py`, `gateway.py` | ✅ deny-by-default, versioned (`POLICY_VERSION`), unknown tool = DENY |
| Capability manager (§4) | `control_plane/capabilities.py` | ✅ hashed tokens, expiry, budgets, scope, revoke |
| Approval manager (§7) | `control_plane/approvals.py` | ✅ args-hash-bound, single-use, 5-min TTL, user-only approve |
| Tool gateway (§8) | `control_plane/gateway.py` | ✅ 17-step sequence; dry-eval + execute paths; audit on every call |
| OS security (§9) | `apps/local-controller/` (Swift/Python), Electron watchdog | ✅ narrow tools only; no shell/root surface in GUI loop |
| Filesystem (§10) | `control_plane/filesystem.py` | ✅ resolved-path roots, traversal/symlink defence, delete always denied |
| Browser security (§11) | `policy.py` + helper sensitive lists | ✅ credential stores blocked; isolated agent Chrome profile (CDP mode) |
| Prompt injection (§12) | `control_plane/injection.py` + `policy.detect_injection` | ✅ trust labels, content can never authorize |
| DLP/privacy (§13) | `control_plane/dataprotection.py` | ✅ PUBLIC→SECRET classes; SECRET outbound always denied |
| Autonomy (§14) | `control_plane/autonomy.py` | ✅ steps/calls/time/concurrency budgets, repeat breaker, spawn ban, 4 modes |
| Multi-agent (§15) | `control_plane/registry.py` (roles) | ✅ planner/reflection/memory/security cannot execute |
| Memory/RAG (§16) | `db/memory_entries.py`, `memory/__init__.py` | ✅ user isolation, provenance, confidence-gated planner context |
| MCP governance (§17) | `control_plane/mcp.py` | ✅ consent + per-tool grants + revoke; execution adapters are the next slice |
| Network (§18) | `control_plane/network.py` | ✅ allow/block lists, redirect-chain revalidation, SSRF core |
| Output safety (§19) | `control_plane/output_validator.py` | ✅ shell/code/sql/url/path/html/email validators |
| Audit (§20) | `control_plane/audit.py` | ✅ hash-chained, tamper-evident, redacted, no agent mutator |
| Kill switch (§21) | `control_plane/killswitch.py` + `/abort` endpoint | ✅ global/task/agent scopes, revokes capabilities on trip |
| Security Center (§22) | Settings → Security Center tab | ✅ all states from live `/control-plane/*` APIs |
| Config (§23) | `db/settings_store.py` safety + locked keys | ✅ validated merges; locked keys forced |
| Red team (§24) | `evals/security/test_control_plane_redteam.py` + suite tests | ✅ 20 scenarios; remaining scenarios covered by existing suites |

## Known limitations (honest)

1. **Capability/approval/audit state is process-local** (in-memory managers). Multi-pod production needs Postgres persistence for `capabilities`, `approvals`, `audit_events` tables — interfaces are already storage-shaped.
2. **MCP execution adapters** are not yet wired into LangGraph tools; governance (registry/consent/revoke/gateway authorization) is enforced, transport execution is the next slice.
3. **Browser shell**: the repo uses Electron + Chrome/CDP today; a CEF-based AO Browser shell would reuse this same control plane unchanged (it is browser-agnostic).
4. **Swift helper** runs unsandboxed as a user-level helper (App Sandbox is incompatible with controlling other apps’ accessibility); mitigations are Hardened Runtime + signing at packaging, TCC prompts, and the protocol policy gate. Entitlements file lands with Phase 6 packaging.
5. **DLP/injection detection is heuristic** — deliberately defence-in-depth only; the gateway/approval boundaries hold even when detection misses.

## Migration notes

- `policy_guard_node` now consults the gateway first; DENY/BLOCKED aborts, REQUIRE_APPROVAL reuses the existing LangGraph `interrupt()` (approval recorded into the control-plane audit trail on resume).
- Legacy `sent_email` tool name kept as a registry alias of `send_email`.
- No existing API contracts changed; `/control-plane/*` is additive.
