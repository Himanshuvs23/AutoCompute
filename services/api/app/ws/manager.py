"""WebSocket connection manager + per-task session (daemon bridge)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from fastapi import WebSocket


@dataclass
class TaskSession:
    task_id: str
    user_id: str
    device_id: str | None = None
    latest_observation: dict = field(default_factory=dict)
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    takeover_event: asyncio.Event = field(default_factory=asyncio.Event)
    resume_future: asyncio.Future | None = None
    created_at: float = field(default_factory=time.time)

    def arm_takeover(self) -> None:
        self.takeover_event.set()

    def clear_takeover(self) -> None:
        self.takeover_event.clear()


class ConnectionManager:
    """Maps (user_id, device_id) -> daemon/UI WebSocket.

    Production note: with multiple API pods, route by (user_id, device_id)
    through Redis Pub/Sub; the session/future contract stays the same.
    """

    def __init__(self) -> None:
        self._sockets: dict[tuple[str, str], WebSocket] = {}
        self._sessions: dict[str, TaskSession] = {}
        self._registered_at: dict[tuple[str, str], float] = {}

    async def register(self, *, user_id: str, device_id: str, ws: WebSocket) -> None:
        self._sockets[(user_id, device_id)] = ws
        self._registered_at[(user_id, device_id)] = time.time()

    async def unregister(self, *, user_id: str, device_id: str) -> None:
        self._sockets.pop((user_id, device_id), None)
        self._registered_at.pop((user_id, device_id), None)

    def list_devices_for_user(self, user_id: str) -> list[dict]:
        return [
            {"device_id": device_id, "user_id": uid, "connected_at": self._registered_at.get((uid, device_id))}
            for (uid, device_id) in self._sockets
            if uid == user_id
        ]

    def session(self, task_id: str, user_id: str, device_id: str | None = None) -> TaskSession:
        sess = self._sessions.get(task_id)
        if sess is None:
            sess = TaskSession(task_id=task_id, user_id=user_id, device_id=device_id)
            self._sessions[task_id] = sess
        if device_id and not sess.device_id:
            sess.device_id = device_id
        return sess

    def get_session(self, task_id: str) -> TaskSession | None:
        return self._sessions.get(task_id)

    async def send_to_device(self, *, user_id: str, device_id: str | None, message: dict) -> bool:
        ws = None
        if device_id:
            ws = self._sockets.get((user_id, device_id))
        if ws is None:
            # Fall back to any socket for this user (single-device dev setups).
            for (uid, _), candidate in self._sockets.items():
                if uid == user_id:
                    ws = candidate
                    break
        if ws is None:
            return False
        try:
            await ws.send_json(message)
            return True
        except Exception:  # noqa: BLE001 - socket may have raced closed
            return False

    def connected(self) -> int:
        return len(self._sockets)


manager = ConnectionManager()
