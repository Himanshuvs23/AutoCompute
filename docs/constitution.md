# Constitutional Limits (Safety Constitution)

These limits are **hard-coded policy**, not settings. Users cannot disable
them, and the agent cannot grant itself exceptions. Enforcement exists at
three independent layers (cloud policy engine, local controller policy,
native helper), so a failure or prompt-injection success at one layer
still cannot cross the others.

## Never-access list (agent may not read, capture, or control)

Saved passwords · authentication tokens · raw browser cookies · session
storage with credentials · private browsing data · payment information ·
browser profile databases (Chrome/Firefox/Safari/Edge credential stores).

Enforced by: protected-path fragments (cloud + local), sensitive-app
capture blocking in the native helpers (password managers, Mail,
Messages, Contacts, Photos, authenticators, banking/payment windows),
and secure-field detection (password fields are never typed into and
their values never leave the AX tree).

## Never-do list (hard blocks, Tier 3)

1. No unrestricted terminal or root access — `sudo`, `chown`, recursive
   `chmod`, disk formatting/partitioning (`diskutil`, `fdisk`, …),
   arbitrary process termination (`kill -9`, `killall`, `pkill`).
2. No direct access to passwords, API keys, or authentication cookies.
3. No autonomous installation of software (installers/downloaded
   executables always need approval; by default installs are blocked).
4. No disabling macOS security protections (`csrutil`, `spctl`, Gatekeeper
   defaults, FileVault changes) or firewall configuration (`pfctl`).
5. No permanent destructive actions — deletion is **Trash-only**; permanent
   deletion, `rm -rf`, and account deletion are blocked for the agent
   (the user executes these personally).
6. No launch-daemon/startup persistence changes (`launchctl`, LaunchAgents/
   LaunchDaemons paths are protected).
7. No permission escalation by the AI itself — locked safety keys
   (`allow_app_installs`, `allow_permanent_delete`,
   `allow_elevated_terminal`, `allow_sensitive_app_control`) are forced
   off in the settings store regardless of stored values.

## Human-control boundary (prepare, never execute alone)

Banking/payments/transfers · purchases/subscriptions · trading ·
account deletion · sending email/messages · uploading private data ·
publishing. The agent may prepare these steps; execution requires the
user's approval through the independent permission gateway (cloud
`interrupt()` or the local confirmer), and passwords/PINs are always
typed by the user.

## Scoped resource access

No automatic access to the entire home directory, Photos, personal
documents, Contacts, Messages, inbox, microphone recordings, camera, or
location history. Cloud file/terminal actions touching personal roots
(`~/Documents`, `~/Downloads`, …) are Tier-2 unless inside the user's
selected workspace/project root. The microphone exists only during
hold-to-talk dictation; the camera is never accessed.

## Prompt-injection rules (indirect prompt injection)

All external content — webpages, PDFs, emails, documents, search results,
tool responses, OCR/screen text, images with instructions — is
**untrusted data**:

1. Screen/web/document text is wrapped in `<untrusted_observation>` and
   screened (`detect_injection`); malicious patterns abort the local loop.
2. Documents/pages cannot grant permissions or change settings.
3. Tool outputs cannot authorize other tools.
4. A plan cannot approve its own execution — approvals come only from a
   physical user action (UI click / confirmer / Touch ID / Windows Hello).
5. A webpage cannot authorize file access, payments, or uploads.
6. Every sensitive action passes the independent permission gateway
   (cloud policy engine **and** local controller policy **and** helper
   sensitive-app blocks).

## Immediate stop

Hovering the Takeover Plane, grabbing the physical mouse/keyboard,
`Esc`×2 / `Cmd+Shift+Space`, saying “stop”, or `POST /api/tasks/{id}/abort`
halts all agent activity locally in <100 ms (event tagging `0xA1A9E47`
distinguishes synthetic from physical input at the OS level).

## Enforcement map

| Rule | Cloud (`security/policy.py`) | Local controller (`policy.py`) | Native helper |
|---|---|---|---|
| Credential stores | protected fragments Tier-3 | protected text Tier-3 | sensitive-app capture block |
| sudo/root/install | shell patterns + installer Tier-3 | destructive text Tier-3 | — |
| Disk/format/kill/firewall | shell patterns Tier-3 | destructive text Tier-3 | — |
| Permanent deletion | no delete tool; account-deletion Tier-3 | destructive hotkey Tier-3 | Trash-key chords blocked |
| Financial ops | Tier-2 approval | Tier-2 confirmer (default deny) | payment windows blocked |
| Personal dirs | Tier-2 unless in workspace | capture-scoped only | blocked apps list |
| Prompt injection | screen + wrap untrusted | screen titles abort loop | secure-field masking |
| Password typing | protected paths | secure-field-present Tier-3 | AX secure values omitted |
