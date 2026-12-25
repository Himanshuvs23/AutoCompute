# Hybrid GUI Computer-Use Architecture (v2)

Status: **active direction** (supersedes cloud-daemon control in
`docs/architecture.md`, which remains as history).

## Principles

1. **The control loop never leaves the Mac.** Screenshot → model → annotate → act → verify runs locally. Cloud is async sync only (auth, tasks, memory, preferences, audit) and is *never* in the click path.
2. **BYOK direct.** The controller calls the user's chosen provider (20-provider catalog) directly from the Mac using the Keychain-stored key. The cloud vault is an optional encrypted sync copy.
3. **GUI-first.** The agent operates real applications through their interfaces (see screen, move/click/type, switch apps). Native accelerators (openpyxl, CDP) exist only as an off-by-default Settings toggle.
4. **Visible intent.** Every action is annotated on screen (highlight box + label) before execution; every step is replayable from annotated frames.
5. **Human is king.** Physical mouse/keyboard, Takeover Plane hover, panic hotkey, or spoken “stop” instantly drops synthetic input locally (`0xA1A9E47` event tagging) — before any network or model call.

## Components

| Component | Tech | Owns |
|---|---|---|
| Electron + React UI | TypeScript | Chat/tasks UI, live mirror, Settings (BYOK/MCP/Skills/Plugins/Voice/Memory/Safety), replay timeline |
| Overlays | Electron windows | Takeover Plane, agent cursor, annotation layer, voice pill (all always-on-top, all-workspaces) |
| Swift Helper | Swift (bundled, signed) | TCC permissions, ScreenCaptureKit, AXUIElement, tagged CGEvent input, takeover tap, annotation drawing, Keychain, Touch ID, mic capture |
| Python Controller | Python + LangGraph | GUI loop, BYOK model routing, policy tiers, memory/preference client, Parakeet STT, verification |
| Cloud (optional sync) | FastAPI + Postgres | Auth, encrypted BYOK vault copy, tasks, memory/preferences, audit sync, settings sync |

## IPC

Swift↔Python: versioned JSON-lines over stdio (see `packages/protocol/v2/`).
Electron↔Python/Swift: spawn/supervise both helpers; forward their JSON events
(cursor, voice, annotations) to renderer windows.

## Memory & preferences

Per-user, cloud-synced (local cache for offline), managed in
*Settings → Memory & habits* (this slice lands the model + planner injection;
full Memory UI is a later phase):

- **Facts & habits**: app routines, file locations, naming, verification style.
- **Risk preferences**: per-app/per-action approval patterns.
- **Corrections**: takeover moments and user corrections, stored only with
  provenance + confidence; sensitive habits require explicit confirmation.
- Planner receives a compact redacted summary every run (“pause at logins”,
  “confirm before deleting”, “prefers GUI Excel”).

## Safety model

- **Passwords**: secure AX fields and password-manager/banking windows are
  detected in Swift; frames are masked locally, secure fields are never
  typed into, blocked apps cannot be controlled (hard Tier-3).
- **Deletion**: Trash-only by default. Permanent delete = Tier 3 → native
  confirm + Touch ID + typed confirmation, with pre-delete snapshot.
- **Keys**: Keychain only on-device; cloud copies are ciphertext only.
- **Audit**: every action (redacted) logged locally, synced opportunistically.

## Folder layout (industry-standard monorepo)

```
apps/
  desktop-electron/     Electron shell + overlay windows
  desktop-ui/           React + TypeScript UI
  local-controller/
    swift/              AutoComputeHelper (native macOS controller)
    python/             autocompute_controller (LangGraph GUI loop)
  local-daemon/         DEPRECATED — superseded by local-controller
services/api/           Cloud sync plane (FastAPI + Postgres)
packages/protocol/v2/   Swift↔Python IPC schema (single source of truth)
evals/gui/              GUI loop evals (mocked display + live opt-in)
docs/                   architecture, security, benchmark, audits
```


## Ephemeral frames (no screenshot storage)

Screenshots are **never stored** — not on disk, not in the DB, not in sync
payloads. A frame lives only in memory for one step's decision
(helper → controller → model over TLS), then its bytes are dropped; only a
change-detection hash and textual step metadata persist. Debug capture to
a file requires an explicit `--out` in the controller CLI. See
`docs/platforms.md` for the full storage policy and platform matrix.


## Implementation status (2026-12-18)
- Swift helper + C# helper (protocol parity), Python GUI loop with
  annotate→act→verify, BYOK-direct model calls, local policy gate.
- Voice steering: Ctrl+Space hold (300 ms confirm) in the Swift tap →
  Parakeet partials/finals pushed into the running loop; spoken "stop"
  pauses instantly. Electron voice pill + cursor overlays live.
- Trash command in both helpers (permanent delete does not exist);
  move_to_trash is Tier-2 (confirmer) in the local loop.
- Legacy `apps/local-daemon` deleted; Electron spawns the controller.
- Remaining: live-display GUI evals opt-in, signed/notarized releases.
