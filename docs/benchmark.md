# Computer-Use Agent Benchmark (snapshot)

Desk-research snapshot used to shape AutoCompute's feature set. "Skydive"
was interpreted as the computer-use agent category (Skyvern, Anthropic
Computer Use, OpenAI Operator/CUA, Manus-class agents). Verify pricing/
limits on vendor sites before relying on them.

| Capability | Skyvern | Anthropic Computer Use | OpenAI Operator/CUA | Manus-class | **AutoCompute (ours)** |
|---|---|---|---|---|---|
| Browser automation | ✅ workflow DSL + LLMs | ✅ via tool-use loop | ✅ hosted browser | ✅ autonomous tasks | ✅ Playwright/CDP (daemon-local) + search |
| Native desktop apps (Excel etc.) | ❌ browser-first | ✅ screenshot+HID | ❌ browser-only | partial | ✅ openpyxl native → open in Excel → verify; HID fallback |
| Visible agent cursor / narration | partial (replays) | ❌ raw screenshots | partial | partial | ✅ glowing cursor overlay + action labels + timeline + replay thumbs |
| Human takeover | ❌ | ❌ (API-level) | ✅ takeover mode | partial | ✅ hardware plane hover / mouse grab / Esc×2 / voice "stop" (<100 ms local) |
| Voice control | ❌ | ❌ | ❌ | partial | ✅ hold Ctrl+Space dictation (Parakeet local), TTS status |
| BYOK (user's own key) | partial | ❌ (API-side) | ❌ | ❌ | ✅ encrypted vault + Keychain cache, per-user routing |
| Local-first execution | cloud browser | self-hostable | cloud | cloud | ✅ daemon on user's Mac; cloud only orchestrates |
| Safety gates | workflow bounds | tool permissions | confirmations | ❌ | ✅ 4-tier policy, cloud **and** daemon enforced, full audit log |
| Checkpoint/resume | workflow state | conversation | session | partial | ✅ LangGraph + Postgres checkpoints |

## Adopt / adapt / ignore

- **Adopt**: Skyvern-style deterministic-first routing (native tools before pixels); Operator-style explicit takeover moments; replay/timeline auditing from all of them.
- **Adapt**: Anthropic-style screenshot grounding only as HID fallback, always after Accessibility-tree actions.
- **Ignore**: cloud-hosted browsers as the only execution surface (cost, privacy, login pain) — AutoCompute runs the browser on the user's machine.

## Positioning

AutoCompute = Skyvern's reliability + Operator's takeover UX + **local desktop control (Excel/Chrome/files) + voice + BYOK**, with a hardware-level human override no cloud agent offers.
