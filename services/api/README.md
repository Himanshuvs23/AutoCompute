# AutoCompute API (FastAPI + LangGraph)

Cloud control plane: authenticated WebSocket gateway, LangGraph agent engine,
4-tier policy enforcement, user-scoped memory, and async workers.

## Run (local dev, in-memory stores)

```bash
pip install -e ./packages/protocol/python -e "./services/api[dev]"
uvicorn app.main:app --app-dir services/api --reload --port 8000
curl localhost:8000/health
```

## Run (production-like, Docker)

See `infra/docker-compose.yml` (Postgres + pgvector, Redis, API, ARQ worker).
