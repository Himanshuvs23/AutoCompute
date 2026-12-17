# Performance & Scalability Budget

Rules applied across the stack (cloud API, Postgres, Redis, desktop app).
Every feature should state its cost against these budgets.

## Cloud API (FastAPI)

| Concern | Mechanism | Budget |
|---|---|---|
| DB connections | **One shared engine per DSN per process** (all stores share its pool); `pool_size=5`, `max_overflow=10`, `pool_recycle=1800s`, `pool_pre_ping`, 15 s connect timeout. Neon *pooler* endpoint multiplexes further. | `pods × 15` ≪ Neon pool budget; add PgBouncer/pooler before raising pools |
| Workers | Stateless gateway pods (Docker: `--workers 2`); LangGraph runs offloaded to ARQ workers in prod | WS heartbeats never blocked by graph execution |
| Rate limits | Per-category token buckets (Redis-backed in prod, in-memory dev): **auth 10/min/IP, task creation 20/min/user, API 120/min** → `429 {detail:"rate_limited"}` | Credential stuffing + run-spawn abuse bounded globally across pods |
| Caching (Redis) | `providers:catalog` 3600 s · `settings:<user>` 60 s (invalidated on PUT) · `tasks:list:<user>` 2 s (invalidated on create/event/final save) · decrypted BYOK config 60 s in-process (invalidated on save/delete) | Cache misses fall through to DB; failures never break requests |
| Payloads | GZip ≥ 1 KiB; request size caps; screenshot bytes never stored or synced (ephemeral) | UI poll payload = task metadata only (~KB) |
| LLM cost | Per-user BYOK keys; model routing (cheap verifier, vision only when needed); last-3-frames context | Quotas enforced per user in Redis |

## Database (Neon Postgres)

- Indexes: `tasks(user_id, created_at)`, `audit_entries(user_id/event/created_at)`, `users(email unique)`, `api_keys(user_id PK)`, `user_settings(user_id PK)`.
- All queries user-scoped; no N+1 (single-row PK lookups, one list query per poll, cached 2 s).
- LangGraph checkpoints live in Postgres (`AsyncPostgresSaver`) — durable interrupts without extra infra.

## Local desktop app (resource-light by design)

| Concern | Mechanism |
|---|---|
| Screenshots | Transient in-memory frames only (1280 px JPEG ≈ 100–250 KB), dropped after each step; helper capture is on-demand, no background recording |
| Polling | Adaptive UI polling: 1.5 s only while a task runs, 5 s idle, 6 s while hidden/minimized |
| Overlays | Cursor/plane/pill windows are tiny transparent surfaces, `showInactive` + click-through (no focus stealing, no timers when idle) |
| Voice | On-device VAD/Parakeet; silence never leaves the Mac; no cloud STT unless opted in |
| Idle cost | No polling loops in helpers; Electron sidecar watchdog only reacts to exits |

## Scaling playbook

1. **More users** → add stateless API pods (Redis limiter/cache already shared; WS fan-out via Redis Pub/Sub when >1 pod).
2. **More DB load** → keep pools small behind the Neon pooler; check `pg_stat_activity` before raising `pool_size`.
3. **More LLM spend** → tighten per-user quotas in Redis; route verifier steps to the cheapest model.
4. **Hot tasks list** → raise list-cache TTL adaptively (2 s now; event-driven invalidation already in place).

## Verification

`services/api/tests/test_performance.py`: cache TTL/LRU/copy-isolation,
rate-limit classification + live 429 integration, shared-engine identity.
Load-test any change touching these paths with k6/Locust against a
staging pod before release.
