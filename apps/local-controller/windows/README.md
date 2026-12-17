# AutoCompute Windows Helper (Windows 11+, x64 / ARM64)

C#/.NET 8 native controller speaking protocol v2 — the Windows twin of the
Swift macOS helper. Same commands, same JSON-lines transport:

| Concern | macOS (Swift) | Windows (this project) |
|---|---|---|
| Capture | ScreenCaptureKit | `Graphics.CopyFromScreen` (virtual screen, DPI-aware) |
| Accessibility | AXUIElement | UI Automation (`System.Windows.Automation`) |
| Input | CGEvent tagged `0xA1A9E47` | `SendInput` with `dwExtraInfo = 0xA1A9E47` |
| Takeover | CGEventTap | `WH_MOUSE_LL` / `WH_KEYBOARD_LL` hooks |
| Annotate | NSWindow overlay | transparent topmost WinForms overlay |
| Secrets | Keychain | DPAPI (`%LOCALAPPDATA%\AutoCompute\byok\`) |
| Confirm | Touch ID | Windows Hello (`UserConsentVerifier`) |

## Build (Windows 11 machine or CI `windows-latest` / `windows-11-arm`)

```powershell
dotnet publish apps/local-controller/windows/AutoComputeHelperWin -c Release -r win-x64 --self-contained false -o out/win-x64
dotnet publish apps/local-controller/windows/AutoComputeHelperWin -c Release -r win-arm64 --self-contained false -o out/win-arm64
```

Frames are ephemeral (in-memory JPEG over the pipe, never written to disk)
— see `docs/platforms.md`. This project is built by the release workflow
on Windows runners; it cannot be compiled on macOS/Linux without the
Windows targeting pack.
