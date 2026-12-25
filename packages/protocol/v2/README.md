# GUI IPC Protocol v2 (Swift helper ↔ Python controller)

Transport: **JSON Lines over stdio**, one UTF-8 JSON object per line,
`\n`-terminated. Requests carry `id`; responses echo `id`. Unsolicited
**events** (no `id`) stream asynchronously: `takeover`, `cursor`, `voice_*`.

Coordinates: **points, top-left origin** of the main display (CGEvent space).
Screenshot payloads also carry pixel size + display size so the controller
can map normalised model coordinates (0–1000) to points reliably.
Synthetic events are tagged `kCGEventSourceUserData = 0xA1A9E47`.

## Commands (Python → Swift)

| Command | Args | Result highlights |
|---|---|---|
| `ping` | — | `{pong:true, version}` |
| `permissions` | — | `{screen, accessibility, microphone, speech}` statuses |
| `request_permissions` | — | triggers system prompts; returns statuses |
| `capture` | `{max_width?}` | `{screenshot_b64,width_px,height_px,display_width_pt,display_height_pt,scale,blocked_sensitive_app,active_app,window_title}` |
| `ax_tree` | `{max_nodes?,max_depth?}` | `{nodes:[{role,title,value,bounds,secure,depth}],active_app,…}` |
| `list_apps` | — | `{apps:[{name,bundle_id,pid,active}]}` |
| `activate_app` | `{bundle_id?\|name?}` | `{activated:bool}` |
| `mouse_move` | `{x,y,label?}` | `{moved:true}` + emits `cursor` event |
| `mouse_click` | `{x,y,button?,double?,label?}` | `{clicked:true}` + `cursor` event |
| `mouse_drag` | `{from_x,from_y,to_x,to_y,steps?}` | `{dragged:true}` |
| `type_text` | `{text}` | `{typed:n}` |
| `type_into_frontmost` | `{text}` | `{typed:n}` — atomic focus-first-editable + type (no focus stealing between calls) |
| `focus_text` | — | `{focused:bool}` — AX-focus the first editable element |
| `hotkey` | `{keys:[…]}` | `{pressed:[…]}` |
| `scroll` | `{dx,dy}` | `{scrolled:true}` |
| `annotate` | `{x,y,width,height,label?,color?,duration_ms?}` | `{shown:true}` |
| `annotate_clear` | — | `{cleared:true}` |
| `keychain_put` | `{account,secret}` | `{stored:true}` (secret never echoed) |
| `keychain_get` | `{account}` | `{found:bool,secret?}` (local pipe only) |
| `keychain_delete` | `{account}` | `{deleted:bool}` |
| `secure_confirm` | `{reason}` | `{approved:bool}` via Touch ID / device auth |
| `trash` | `{path}` | `{trashed:true}` — moves to Trash (recoverable); permanent delete does not exist in this protocol |

## Events (Swift → Python/Electron)

| Event | Payload |
|---|---|
| `takeover` | `{reason:"hover_plane"\|"physical_mouse"\|"physical_keyboard"\|"panic_hotkey", x, y}` |
| `cursor` | `{x, y, label, state}` — every synthetic move/click |
| `voice_state` | `{recording:bool, pending?:bool}` |
| `voice_partial` | `{transcript}` |
| `voice_final` | `{transcript}` |

## Errors

Responses: `{id, ok:false, error:"<code>", message:"…"}`. Codes:
`permission_denied`, `sensitive_app_blocked`, `app_not_found`,
`invalid_args`, `internal_error`. Sensitive-app captures return
`ok:true` with `blocked_sensitive_app:true` and **no screenshot bytes**.
