# Threat Model

## Assets
User credentials & BYOK keys · browser cookies/sessions · personal files
& photos · financial accounts · OS integrity (persistence, security
settings) · audit integrity · cloud Postgres data (tasks/memory).

## Trust boundaries
1. **LLM → tools**: model output is untrusted input (schema-validated,
   gateway-authorized, never executed raw).
2. **Screen/web/documents → context**: untrusted data, wrapped and
   labelled; can never authorize actions or modify policy.
3. **Cloud API ← user devices**: JWT + device binding; per-user scoping
   on every query (tasks, memory, keys, settings, capabilities).
4. **Python controller → Swift/Windows helper**: local IPC only; helper
   enforces sensitive-app blocks and secure-field rules itself.
5. **MCP servers → agent**: untrusted until registered + consented +
   per-tool granted; revocable instantly.

## STRIDE summary

| Threat | Example | Primary control |
|---|---|---|
| Spoofing | Forged approval/capability token | Hashed tokens, user/session/args binding, single-use |
| Tampering | Modified approval args, audit edits | Args-hash binding; hash-chained audit (`verify_chain`) |
| Repudiation | “I never approved that” | Audit events with approval refs (redacted, append-only) |
| Info disclosure | Cookie/credential exfil, secret in prompt | Protected paths, DLP SECRET deny, capture blocking, redaction |
| Denial of service | Infinite loop, tool-call flood | Autonomy budgets, repeat breaker, rate limits |
| Elevation | sudo, launchd persistence, self-grant | Tier-3 blocks, locked safety keys, role gates, kill switch |

## Abuse cases → evals
See `evals/security/test_control_plane_redteam.py` (scenarios 1–30 mapped)
plus `services/api/tests/test_constitution.py` and
`test_control_plane.py`. Dangerous actions are asserted blocked **at the
gateway**, with zero executor invocations recorded.
