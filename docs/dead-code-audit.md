# Dead-Code Audit

Tooling: `ruff check` (clean) + `vulture --min-confidence 80` over
`services/api/app`, `apps/local-daemon/autocompute_daemon`,
`packages/protocol`. Verdicts:

## Removed in this pass
- `services/api/app/main.py`: bottom-of-file `Request` import + apologetic comment → moved into the top import block.
- `apps/desktop-ui/src/App.tsx`: `void React;` JSX-runtime hack + unused default React import.
- `apps/local-daemon/.../audio/recorder.py`: unused lambda parameter names (`frames`/`time_info` → `_frames`/`_time_info`).

## Kept intentionally (false positives / documented seams)
- `double` params on `click()` (OSAdapter contract; macOS/Windows impls) — interface completeness for future double-click support.
- `keysym` param on `TakeoverMonitor.on_key_event` — public keyword API used by tests/callers.
- `ctx` param on ARQ `run_agent_task` — required by the ARQ worker protocol.
- Sync `build_graph_with_settings` path — dev/test graph wiring; production API uses `build_graph_async`.
- Cloud↔daemon mirrored redactors and Excel builders — deliberate defense-in-depth / hybrid routing (see `docs/security.md`, `docs/architecture.md`); unification into the protocol package is a future refactor, not a deletion.
- Legacy tool aliases (`sendEmail`→`sentEmail`) — planner compatibility shim.

## Generated artifacts (gitignored, never committed)
`dist/`, `*.tsbuildinfo`, `__pycache__/`, `.venv/`, local `.env`.

## Re-run
```bash
.venv/bin/ruff check services/api apps/local-daemon evals packages/protocol/python
.venv/bin/vulture services/api/app apps/local-daemon/autocompute_daemon --min-confidence 80
```

## Cleanup pass (2026-12-18)
- Deleted superseded `docs/architecture.md` (v1 cloud-daemon design);
  references point to `docs/hybrid-architecture.md`.
- Fixed vulture-flagged unused lambda parameters in the daemon recorder
  (`frames`/`time_info`/`status` → `_frames`/`_time_info`/`_status`).
- Physically removed local junk (`.DS_Store` files, `__pycache__/`,
  `.pytest_cache/`, `.ruff_cache/`) — all gitignored, zero tracked files.
- Updated stale TODOs in `docs/security.md` (Postgres stores, async
  checkpointer, Windows helper are done).
- Remaining vulture hits are documented false positives: OSAdapter
  `double` params (interface), `keysym` (public keyword API), ARQ `ctx`.
- Intentionally kept: legacy `apps/local-daemon` (Electron still spawns
  it for voice/cursor today; removal tracked for Phase 6), sync graph
  builder (dev/test helper), cloud↔local redactor/Excel mirrors.


## Phase 6 purge (2026-12-18)
- Deleted `apps/local-daemon/` entirely (cloud-WS daemon superseded by
  `apps/local-controller/`). Its still-needed audio/redaction modules
  were copied into `autocompute_controller/audio/` + `redaction.py`
  with behaviour-preserving imports; voice-pipeline tests migrated.
- Electron now spawns `autocompute_controller.main`; pytest/Makefile
  point at the controller. `evals/` imports rewired to the controller.
- Legacy tests for the deleted packages (takeover monitor, terminal
  gate) were superseded by controller tests (policy/loop/voice) and
  the cloud constitution/control-plane suites — net coverage grew.
