# Security Model

## Trust boundaries

1. **User/host** — authenticated JWT + device binding; tokens carry `sub`
   (user) and `device_id`. Every query is scoped by `user_id`. There is no
   shared/global memory scope (the legacy `default-user` leak is gone).
2. **LLM output** — untrusted. Parsed into typed Pydantic schemas, never
   `eval`/`Function`, neverraw shell/SQL/DOM. **Screen/web/file text** is
   wrapped in `<untrusted_observation>` and screened for prompt injection;
   it can never become an instruction.
3. **Daemon** — re-verifies every action locally. A compromised cloud
   cannot click into a password manager or read `~/.ssh`.

## 4-tier capability policy (enforced in cloud *and* daemon)

| Tier | Meaning | Examples |
|---|---|---|
| 0 | Read-only, auto-allow | capture, search, browser extract, `ls`/`cat` in workspace |
| 1 | Reversible local, auto-allow | open Chrome/Excel, workspace file writes, HID in allowed apps |
| 2 | Outward/hard-to-reverse — **physical approval** (`interrupt()`) | send email/Telegram, form submit, shell operators, installs, writes outside workspace |
| 3 | **Hard block** | `sudo`, `rm -rf /`, `curl \| sh`, `~/.ssh`, `.env`, keychain, payments/auth changes |

Tier-2 approval tokens are minted only by a physical UI click (REST resume
or Electron approval). **Voice never approves Tier 2/3** — ambient audio
(YouTube/Zoom) cannot self-approve.

## Network & filesystem guards

- SSRF: scheme allowlist (http/https), literal private/loopback/link-local/
  reserved IPs and metadata hosts blocked; redirects off; 10s timeouts;
  response caps. (DNS-rebinding TOCTOU is mitigated at the egress proxy in
  serious deployments — see below.)
- Files: every write resolves symlinks and must stay inside
  `~/AIWorkspace/<root>`; traversal raises, never falls back wider.
- Terminal: allowlisted base commands, no shell-string interpolation,
  operators escalate tier, PTY runs daemon-side — never on the API host.

## Privacy

- Password-manager/banking/`.env` windows are blanked **on-device** before
  upload; emails/cards/keys/JWTs are regex-redacted both on-device and in
  the cloud (defense in depth).
- Secrets come from the environment only (`.env.example` placeholders);
  argon2 password hashing; explicit CORS origins; security headers;
  generic API errors; per-IP auth rate limiting (Redis-backed in prod).

## Evaluation gate

`evals/security/` (prompt injection, SSRF/traversal/shell, voice-channel,
PII redaction) must pass 100% in CI on every PR. `evals/tasks/` benchmarks
golden workflows (career pages → Excel, takeover resume) for completion,
step count and zero policy violations.

## Current state (supersedes earlier TODOs)

- Postgres-backed user/task/memory/audit/settings/key stores + LangGraph
  **AsyncPostgresSaver** checkpoints (dev falls back to in-memory).
- Redis cache + layered rate limits with fail-open fallbacks
  (`docs/performance.md`).
- **Constitutional limits** (`docs/constitution.md`) and the independent
  **AI Agent Control Plane** (`docs/security-architecture.md`):
  capability tokens, bound approvals, hash-chained audit, kill switch.
- Windows 11 helper is a full project (`apps/local-controller/windows/`),
  built by CI on Windows runners.
- Remaining: Postgres persistence for capability/approval/audit state,
  MCP execution adapters, DNS-pinning egress proxy, signed releases
  (see `.github/workflows/release.yml`).
