# AutoCompute

**Permission-aware AI agent for your computer** — it sees your screen, moves a visible cursor,
clicks, types, switches apps and operates software through its GUI, guided by voice or chat,
with hard safety limits enforced *outside* the LLM. Local-first hybrid architecture:
**Swift/C# native helpers + Python LangGraph controller + React/Electron UI**, with an optional
cloud sync plane (FastAPI + Postgres) for tasks, memory, preferences and settings.

> Principle: **the agent proposes, the Control Plane decides.** The LLM can never grant itself
> permissions, approve its own actions, read passwords/cookies, or bypass the user.

---

## Features

- **GUI computer-use loop** — screenshot + accessibility tree → model decision → highlight
  annotation → tagged HID action → verify, with app switching, typing, hotkeys, drag/scroll.
- **Visible agent cursor** — glowing cursor with state colours, action labels and click ripples;
  every step annotated and replayable from the timeline.
- **Instant human takeover** — hover the top Takeover Plane, grab the physical mouse,
  press `Esc`×2 / `Cmd+Shift+Space`, or say “stop”: synthetic input freezes locally in <100 ms.
- **Voice commands** — hold `Ctrl+Space` to dictate (300 ms tap-ignore, live partials pasted
  into the task box, auto-start on release, spoken confirmations via TTS).
- **BYOK models (20 providers)** — OpenAI, Anthropic, OpenRouter, Google, Groq, DeepSeek,
  Mistral, xAI, Cohere, Together, Fireworks, Perplexity, Cerebras, SambaNova, Hugging Face,
  Azure, Ollama, LM Studio + custom endpoints. Your key stays in the OS Keychain (+ encrypted
  cloud vault copy); model calls go **directly from your Mac**.
- **Memory & habits** — the agent learns your routines/preferences/corrections (confirmable,
  editable, deletable in Settings → Memory & habits) and plans around them.
- **Skills, plugins & MCP governance** — toggleable agent skills, plugin permission scopes,
  MCP server registry with per-tool consent and instant revocation.
- **Recipes already working** — career-pages → Excel workbook, web research, safe math,
  approval-gated email, multi-step GUI tasks with checkpoints/resume after takeover.

## Safety constitution (non-negotiable)

`sudo`/root, arbitrary shell, `rm -rf`, disk formatting, firewall/security-setting changes,
launch-daemon persistence, credential/cookie/token extraction, autonomous installs,
permanent deletion (Trash-only), and financial execution are **hard-blocked in code at three
independent layers** (cloud policy → local controller policy → native helper). Passwords/PINs
are only ever typed by you; sensitive apps (password managers, Mail, Messages, Photos,
banking/payment) cannot be captured or controlled; screenshots are **ephemeral** (in memory
for one step, never stored). Full spec: [`docs/constitution.md`](docs/constitution.md) ·
[`docs/security-architecture.md`](docs/security-architecture.md) · [`docs/threat-model.md`](docs/threat-model.md).

## Architecture

```
Electron + React UI ── Overlays: Takeover Plane · Agent cursor · Annotations · Voice pill
        │ IPC
Swift helper (macOS) / C# helper (Windows)        Python controller (LangGraph-ready loop)
  capture · AX/UIA tree · tagged HID · takeover     BYOK model calls · policy · memory client
  Keychain/DPAPI · Touch ID/Hello · mic             voice STT (Parakeet) · skill gating
        └──────────────────┬────────────────────────┘
                           │ HTTPS sync only (never in the control loop)
              FastAPI + Postgres (Neon): auth · tasks · memory/preferences
              settings · encrypted BYOK vault · audit sync · Redis cache/rate limits
```

The **AI Agent Control Plane** (`services/api/app/security/control_plane/`) sits between every
agent and every tool: capability tokens (hashed, expiring, scoped), args-bound single-use
approvals, deterministic risk engine, autonomy budgets, DLP, filesystem/network guards,
MCP governance, hash-chained audit log, and a global kill switch — visible live in
**Settings → Security Center**.

## Repository layout

```
apps/
  desktop-electron/        Electron shell (windows, overlays, sidecar supervision)
  desktop-ui/              React + TypeScript + Vite UI (Tasks + Settings/Security Center)
  local-controller/
    swift/                 AutoComputeHelper — native macOS controller (macOS 15+, arm64)
    windows/               AutoComputeHelperWin — native Windows controller (Win11 x64/ARM64)
    python/                autocompute_controller — GUI loop, model deciders, policy
  local-daemon/            Legacy daemon (deprecated, see docs/dead-code-audit.md)
services/api/              FastAPI cloud sync plane + LangGraph engine + Control Plane
packages/protocol/         Shared schemas (v2 GUI IPC: Swift/C# ↔ Python)
evals/                     Red-team + golden-workflow eval suites (CI-gated)
infra/                     Docker Compose (Postgres+pgvector, Redis, API, ARQ worker)
docs/                      architecture · constitution · security · performance · platforms
```

## Quick start

**Prerequisites:** macOS 15+ on Apple Silicon (M1→latest) *or* Windows 11+ (x64/ARM64);
Python 3.11+, Node 22+, Swift 6 (macOS) / .NET 8 (Windows) for native builds.

```bash
# 1. Environment (never commit .env)
cp .env.example .env
#    DATABASE_URL=postgresql://… (Neon)  ·  BYOK_MASTER_KEY=$(openssl rand -base64 32)
#    USE_IN_MEMORY_STORES=true            (dev default: no DB needed)

# 2. Python env + packages
python3 -m venv .venv && source .venv/bin/activate
pip install -e ./packages/protocol/python -e "./services/api[dev]" \
            -e "./apps/local-daemon[dev]" -e "./apps/local-controller/python[dev]"

# 3. (Optional, Postgres mode) create tables + seed demo user
python services/api/scripts/init_db.py

# 4. Cloud sync API + UI
uvicorn app.main:app --app-dir services/api --reload --port 8000
npm --prefix apps/desktop-ui install && npm --prefix apps/desktop-ui run dev
#    Sign in: demo@autocompute.local / demo-password-123

# 5. Native helper + GUI controller (macOS)
swift build --package-path apps/local-controller/swift
python -m autocompute_controller.main permissions   # grant Screen Recording + Accessibility once
python -m autocompute_controller.main capture-demo  # ephemeral frame check (nothing written)
python -m autocompute_controller.main run --goal "open Notes and type: hello" --decider heuristic

# 6. Desktop app (Electron spawns helpers; needs a login token for the daemon)
AUTOCOMPUTE_TOKEN=<jwt> npm --prefix apps/desktop-electron install && npm --prefix apps/desktop-electron start
```

## Testing

```bash
.venv/bin/pytest -q                      # unit + integration + red-team suites
.venv/bin/ruff check services/api apps/local-controller/python apps/local-daemon evals
npm --prefix apps/desktop-ui run build   # UI production build
npm --prefix apps/desktop-electron run build
```

## Performance & scaling

Shared DB pools (one engine per DSN), Redis cache (providers 1 h · settings 60 s ·
task list 2 s, all write-invalidated), layered rate limits (auth 10/min · tasks 20/min ·
API 120/min, fail-open to in-memory), adaptive UI polling, 1280 px ephemeral frames.
Budgets and scaling playbook: [`docs/performance.md`](docs/performance.md).

## Packaging targets

| Target | Minimum | Artefact |
|---|---|---|
| macOS | 15+, Apple Silicon | `AutoCompute-<ver>-macos-arm64.dmg` |
| Windows | 11+ | `AutoCompute-<ver>-windows-x64.exe`, `…-windows-arm64.exe` |

Release workflow (`.github/workflows/release.yml`) builds all three on tags;
signing/notarization activate when Apple/Microsoft secrets are configured.
Details: [`docs/platforms.md`](docs/platforms.md).

## Documentation

[`docs/hybrid-architecture.md`](docs/hybrid-architecture.md) ·
[`docs/constitution.md`](docs/constitution.md) ·
[`docs/security-architecture.md`](docs/security-architecture.md) ·
[`docs/threat-model.md`](docs/threat-model.md) ·
[`docs/performance.md`](docs/performance.md) ·
[`docs/platforms.md`](docs/platforms.md) ·
[`docs/benchmark.md`](docs/benchmark.md) ·
[`docs/dead-code-audit.md`](docs/dead-code-audit.md) · [`CHANGELOG.md`](CHANGELOG.md)
