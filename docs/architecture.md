# AutoCompute Architecture

## Planes

| Plane | Where | Responsibility |
|---|---|---|
| **Desktop UI + HUD** | Electron + React (`apps/`) | Chat/task UI, terminal drawer, approvals, transparent **Takeover Plane** overlay |
| **Local OS Daemon** | Python sidecar (`apps/local-daemon`) | ScreenCaptureKit/Quartz capture, `AXUIElement` tree, `0xA1A9E47`-tagged HID, `CGEventTap` hardware hook, scoped PTY, Playwright CDP, `openpyxl`, local PII redactor + independent policy gate, voice (Silero VAD seam + `faster-whisper`) |
| **Cloud Control Plane** | FastAPI (`services/api`) | JWT/device auth, WebSocket gateway, LangGraph engine, policy engine, memory, audit events |
| **Async Workers** | ARQ/Redis (`app.workers`) | Off-gateway LangGraph execution so WS heartbeats never block |

## Agentic loop (LangGraph)

```
ingest -> planner -> observe -> reasoner -> policy_guard -> dispatch -> verify
             ^                                                             |
             +------------------- (next milestone) ------------------------+
verify -> summarize (memory update) -> END
```

- `interrupt()` freezes state in the checkpointer for **human takeover**
  and **Tier-2 approvals**; `Command(resume=...)` resumes on the new screen.
- Hybrid routing: deterministic tools first (safe-AST math, Excel build,
  workspace files, SSRF-guarded search/API), daemon tools second
  (capture/HID/terminal/browser/open-app). HID is the last resort.
- Stuck-loop circuit breaker: 3 no-progress observations or `max_steps`
  aborts the run with a clear summary.

## Human takeover (`0xA1A9E47`)

Every synthetic event carries `kCGEventSourceUserData = 0xA1A9E47`. A
`CGEventTap` listener (daemon) plus the Electron plane classify every
other event as physical:

1. cursor enters the top **Takeover Plane** (8px strip + pill),
2. physical mouse moves >25px from the last synthetic position
   ("cursor fight"), or any physical click/scroll/keypress,
3. panic hotkey (`Cmd+Shift+Space`, `Esc`×2) or voice `"stop"/"pause"/"take control"`.

The daemon drops in-flight cloud commands **locally** and emits
`takeover_event`; the graph interrupts, the user works manually, then
**Resume AI** re-observes and continues from the checkpoint.

## Protocol

`packages/protocol` is the single source of truth (Pydantic + TS mirrors):
`ActionCommand`, `ActionResult`, `ScreenObservation`, `TakeoverEvent`,
`ApprovalRequest/Decision`, `VoiceTranscriptEvent`, `StreamEvent`.

## Scaling to many users

- Stateless FastAPI pods behind a load balancer; WS routing by
  `(user_id, device_id)` (Redis Pub/Sub fan-out in multi-pod deploys).
- Browser/screen/Excel compute happens on the **user's** Mac (or an
  ephemeral per-user VDI in enterprise mode) — the cloud never runs
  Playwright per user.
- Postgres + pgvector for checkpoints/memory with mandatory `user_id`
  scoping; Redis for queues/rate limits; S3/R2 presigned URLs for
  screenshots/recordings/artifacts.
- LLM routing: cheap model for verify/summarize, vision model only for
  ambiguous grounding; last-3-screenshots context window; per-user quotas.
