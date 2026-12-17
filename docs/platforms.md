# Platform Matrix & Packaging

AutoCompute ships as a local-first desktop app. The GUI control loop runs
entirely on the user's machine; installers are produced per platform at
release time (see `.github/workflows/release.yml`).

| Target | OS | Arch | Artefact | Native helper |
|---|---|---|---|---|
| macOS | **macOS 15 (Sequoia) or later** | Apple Silicon **arm64** (M1 → latest; no Intel) | `AutoCompute-<ver>-macos-arm64.dmg` (+ zip for updates) | Swift `AutoComputeHelper` (ScreenCaptureKit, AXUIElement, CGEvent) |
| Windows | **Windows 11 or later** (build 22000+) | **x64** and **ARM64** | `AutoCompute-<ver>-windows-x64.exe`, `AutoCompute-<ver>-windows-arm64.exe` (NSIS) | C# `AutoComputeHelperWin` (Win32 SendInput tagged, UI Automation, low-level hooks) |

Both helpers speak the same protocol v2 (`packages/protocol/v2/`):
`platform`/`arch` are reported by `ping`; the React/Electron UI and the
Python controller are platform-agnostic.

## Ephemeral screenshots (storage policy)

**Screenshots are never stored.** Frames exist only in memory:

- Swift/Windows helper → IPC pipe → Python controller memory → model request (TLS, BYOK provider).
- Dropped immediately after the step's decision/verify; only a SHA-256
  *hash* (for change detection) and textual step metadata are retained.
- Nothing screenshot-shaped is written to disk, the local DB, cloud
  storage, sync payloads, logs, or crash reports. Debug capture to a
  file requires an explicit `--out` flag in the controller CLI.
- Sensitive-app frames are blocked at capture time and never leave the helper.

This keeps steady-state storage at ~zero regardless of session length —
the cost model is per-model-call pixels, not gigabytes of video.

## Packaging (release workflow)

GitHub Actions matrix (`.github/workflows/release.yml`):

- `macos-latest` (arm64): `swift build -c release` → electron-builder `--mac --arm64` → `.dmg`/`.zip`; notarization only when Apple secrets are set.
- `windows-latest` (x64): `dotnet publish -r win-x64` → electron-builder `--win --x64` → NSIS `.exe`.
- `windows-11-arm` (arm64): `dotnet publish -r win-arm64` → electron-builder `--win --arm64` → NSIS `.exe`.

The Electron bundle embeds: UI (`dist/`), Python controller (PyInstaller
onedir), and the platform native helper (Swift binary / .NET published
helper) — all code-signed where certificates are configured.
