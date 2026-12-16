"""Async worker entry points (ARQ).

Production topology: the FastAPI gateway only terminates HTTP/WebSocket and
enqueues jobs; LangGraph runs execute in this worker pool behind Redis.
In dev (`USE_IN_MEMORY_STORES=true`) `app.main` runs the same coroutine
inline via `asyncio.create_task`, so behaviour is identical.
"""

from __future__ import annotations

import logging
from typing import ClassVar

log = logging.getLogger("autocompute.workers")


async def run_agent_task(ctx: dict, task_id: str, user_id: str, goal: str) -> dict:
    """ARQ job: execute one LangGraph run for `task_id`.

    The full run loop lives in `app.main.run_task_graph` so the gateway and
    worker share exactly one implementation.
    """
    from app.main import run_task_graph

    return await run_task_graph(task_id=task_id, user_id=user_id, goal=goal)


try:  # ARQ settings are only constructed when arq is installed (prod extra).
    from arq.connections import RedisSettings

    class WorkerSettings:  # type: ignore[no-redef]
        functions: ClassVar[list] = [run_agent_task]
        redis_settings = RedisSettings.from_dsn("redis://localhost:6379/0")

except Exception:  # noqa: BLE001 - dev installs don't need arq
    WorkerSettings = None  # type: ignore[assignment]
