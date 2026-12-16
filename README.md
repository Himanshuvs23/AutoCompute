# AutoCompute

**Autonomous macOS-first Desktop AI Agent Platform** powered by **Python (LangChain + LangGraph + FastAPI)**, an **Electron + React Desktop App**, a **Local macOS OS Daemon** (`0xA1A9E47` hardware-tagged HID control + instant hover Takeover Plane + Voice Commands), and a **Continuous Security & Eval Pipeline**.

---

## Architecture Overview

```text
Electron Desktop App + React UI + Hover Takeover Plane (0xA1A9E47)
        │  IPC / Local WS
        ▼
Local Python Daemon (macOS Sidecar)
  • ScreenCaptureKit / Quartz + AXUIElement A11y Tree
  • CGEventPost (tagged 0xA1A9E47) + CGEventTap Hardware Takeover Hook
  • Silero VAD + Whisper Voice Fast-Path ("Stop" / "Pause" / "Take control")
  • Local PII & Password-App Redactor + Independent Tier 2/3 Policy Gate
  • Scoped PTY Terminal + Playwright CDP + openpyxl Excel Builder
        │  Authenticated WSS
        ▼
FastAPI Cloud Control Plane + Async Workers (ARQ / Redis)
  • LangGraph StateGraph (Observe → Plan → Reason → Policy → Dispatch → Verify)
  • langgraph.types.interrupt() for Instant Human Takeover & Tier-2 Approvals
  • PostgreSQL + pgvector (User-scoped Memory & Checkpoints)
  • Multi-model OpenRouter / OpenAI Router + Prometheus/OTel Observability
```

---

## Repository Structure

```text
AutoCompute/
├── apps/
│   ├── desktop-electron/    # Electron shell, Python sidecar spawner, Takeover Plane HUD
│   ├── desktop-ui/          # React + TypeScript + Vite desktop UI
│   └── local-daemon/        # Python macOS OS sidecar (HID, A11y, Screen, Voice, PTY, Excel)
├── services/
│   └── api/                 # FastAPI gateway, LangGraph agent engine, Policy engine, Workers
├── packages/
│   └── protocol/            # Shared WebSocket & ActionCommand schemas (Python + TypeScript)
├── evals/
│   ├── security/            # Prompt-injection, SSRF, traversal, takeover & PII redaction evals
│   └── tasks/               # End-to-end LangGraph workflow & human-takeover resume evals
├── infra/                   # Docker Compose (Postgres+pgvector, Redis, API, Worker)
└── .github/workflows/       # CI: lint, security evals, LangGraph task evals, TS build
```

---

## Quick Start (Local Development)

### 1. Environment
```bash
cp .env.example .env
# Fill in OPENAI_API_KEY (OpenRouter or OpenAI), JWT_SECRET, etc.
```

### 2. Python Backend + Protocol + Daemon (Virtualenv)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ./packages/protocol/python -e "./services/api[dev]" -e "./apps/local-daemon[dev]"
```

### 3. Run Security & Agent Evals
```bash
pytest evals -v
```

### 4. Start Cloud Stack (Docker) or Local FastAPI
```bash
# Option A: Docker Compose (Postgres + pgvector + Redis + FastAPI + ARQ Worker)
docker compose -f infra/docker-compose.yml up --build

# Option B: Local FastAPI dev server (in-memory dev stores)
uvicorn app.main:app --app-dir services/api --reload --port 8000
```

### 5. Start Desktop UI & Electron Shell
```bash
npm --prefix apps/desktop-ui install
npm --prefix apps/desktop-electron install
npm --prefix apps/desktop-ui run dev
npm --prefix apps/desktop-electron run dev
```

---

## Security & Human Takeover Guarantees
- **Hardware Tagging (`0xA1A9E47`)**: Every synthetic mouse/keyboard event injected by AutoCompute carries `kCGEventSourceUserData = 0xA1A9E47`. Any physical mouse movement, cursor-fight (`>25px`), hover on the top **Takeover Plane**, or panic hotkey (`Esc×2` / `Cmd+Shift+Space`) drops synthetic control locally in `<10ms`.
- **Voice Fast-Path**: Saying `"stop"`, `"pause"`, or `"take control"` locks HID locally before touching the cloud.
- **4-Tier Risk Policy**: Enforced both in Cloud LangGraph (`policy_guard`) and independently in the Local Daemon. Tier 3 actions (`.ssh`, Keychain, `sudo`, payments) are hard-blocked; Tier 2 actions require explicit physical approval (`interrupt()`).
