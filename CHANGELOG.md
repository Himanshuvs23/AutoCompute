# Changelog

## [Unreleased]

### Optimized
- Shared per-DSN DB connection pools (one engine per process, recycle + pre-ping + timeouts) instead of per-store pools.
- Redis cache layer (in-memory fallback): providers catalog 1h, user settings 60s, task list 2s — all invalidated on writes; decrypted BYOK config cached 60s.
- Layered rate limits (auth 10/min, task-create 20/min/user, API 120/min) with fail-open Redis→in-memory fallback; GZip responses; 2 uvicorn workers in Docker.
- Local app: 1280px model frames, reused HTTP client (keep-alive) in the controller, adaptive UI polling (1.5s running / 5s idle / paused hidden).
- docs/performance.md budgets + scaling playbook.

### Added
- Production wiring: Postgres checkpointer factory with MemorySaver fallback, Redis-backed rate-limiter seam, redacting audit log on auth/task/takeover/voice events.
- Windows OS-adapter seam behind the common `OSAdapter` interface + Electron→daemon stdin control channel (`handle_control_line`).
- macOS release workflow (electron-builder DMG, optional signing/notarization when Apple secrets are configured).
- FastAPI + LangGraph agentic engine (Observe→Plan→Reason→Policy→Dispatch→Verify) with checkpointed human-takeover and Tier-2 approval interrupts.
- macOS local daemon: `0xA1A9E47`-tagged HID control, hardware takeover hook (hover plane / cursor-fight / panic hotkey / voice stop), accessibility-tree + screen capture seam, workspace-jailed PTY terminal, `openpyxl` Excel builder, Playwright browser step, local PII redactor and independent policy gate.
- Electron desktop shell with transparent Takeover Plane overlay, tray, global panic shortcuts and Python sidecar supervision; React + TypeScript + Vite desktop UI.
- Voice command channel: local stop fast-path plus `faster-whisper` STT seam; voice can never approve Tier-2/3 actions.
- 4-tier policy engine, SSRF/path/shell guards, safe-AST math evaluator, user-scoped memory.
- Security & task eval suites gating CI; Docker Compose stack (Postgres+pgvector, Redis, API, ARQ worker); GitHub Actions CI.
- Shared protocol schemas (Python + TypeScript) between UI, daemon and cloud.

### Security
- Fixed legacy prototype issues: `Function()` eval in math tool, shell execution on the API host, wildcard CORS, and the global `default-user` memory scope shared across users.
