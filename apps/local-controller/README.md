# AutoCompute Local Controller (Hybrid GUI Computer-Use)

Industry-layout monorepo slice for the local-first architecture in
`docs/hybrid-architecture.md`:

```
local-controller/
├── swift/                  AutoComputeHelper (native macOS)
│   └── Sources/AutoComputeHelper/
│       ├── main.swift          JSON-lines IPC loop + takeover tap
│       ├── Capture.swift       ScreenCaptureKit screenshots
│       ├── Accessibility.swift AX tree, app list/activation
│       ├── Input.swift         Tagged synthetic HID input
│       ├── Annotate.swift      On-screen highlight overlay
│       ├── Security.swift      Sensitive-app detection, Keychain, Touch ID
│       └── Permissions.swift   TCC status + prompts
└── python/
    └── autocompute_controller/
        ├── client.py           Swift helper IPC client
        ├── protocol.py         GuiAction schema + coordinate mapping
        ├── model.py            BYOK direct decider + heuristic decider
        ├── policy.py           Local safety policy (Tier blocks)
        ├── loop.py             Observe→decide→annotate→act→verify
        └── main.py             CLI (ping/permissions/capture-demo/run)
```

## Build the Swift helper

```bash
swift build --package-path apps/local-controller/swift
# binary: apps/local-controller/swift/.build/debug/AutoComputeHelper
```

## Run the controller

```bash
.venv/bin/pip install -e ./packages/protocol/python -e "./apps/local-controller/python[dev]"
.venv/bin/python -m autocompute_controller.main ping
.venv/bin/python -m autocompute_controller.main permissions
.venv/bin/python -m autocompute_controller.main capture-demo --out /tmp/shot.jpg
.venv/bin/python -m autocompute_controller.main run --goal "open Notes and type: hello" --decider heuristic
AUTOCOMPUTE_BYOK_API_KEY=sk-... .venv/bin/python -m autocompute_controller.main run --goal "..." --decider model
```

## Permissions (one-time, on your Mac)

Screen Recording + Accessibility are required for real capture/input.
The helper reports `denied` until you grant them to the helper binary
(or to the terminal/Electron app launching it) in
*System Settings → Privacy & Security*. AX tree and app listing work
with Accessibility alone; screenshots need Screen Recording.

## Status

Phase 1–2 slice: helper + IPC + Python loop (sequential orchestrator;
LangGraph lift is the next slice). The legacy `apps/local-daemon`
package is deprecated — see `docs/dead-code-audit.md`.
