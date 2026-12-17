"""Emergency kill switch (outside LLM/agent reach).

Trip/reset require an explicit human actor id: the gateway rejects any
attempt where the actor is an agent identity (prefix `agent:`). Tripping
revokes capability tokens for the target scope via registered callbacks.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger("autocompute.control_plane.killswitch")
import time
from dataclasses import dataclass


@dataclass
class KillSwitchState:
    active: bool = False
    reason: str = ""
    tripped_by: str = ""
    tripped_at: float | None = None
    scope: str = "global"  # global | task:<id> | agent:<id>


class KillSwitch:
    def __init__(self) -> None:
        self._state = KillSwitchState()
        self._lock = threading.Lock()
        self._on_trip_callbacks: list[object] = []

    @staticmethod
    def _assert_human(actor_id: str) -> None:
        if not actor_id or actor_id.startswith("agent:"):
            raise PermissionError("kill switch is accessible only to the authorized user")

    def on_trip(self, callback) -> None:
        self._on_trip_callbacks.append(callback)

    def trip(self, *, actor_id: str, reason: str = "user emergency stop", scope: str = "global") -> KillSwitchState:
        self._assert_human(actor_id)
        with self._lock:
            self._state = KillSwitchState(
                active=True, reason=reason, tripped_by=actor_id,
                tripped_at=time.time(), scope=scope,
            )
            state = self._state
        for callback in list(self._on_trip_callbacks):
            try:
                callback(scope, reason)  # type: ignore[operator]
            except Exception as exc:  # noqa: BLE001 - callbacks must not block the trip
                log.debug("kill-switch trip callback failed: %s", exc)
        return state

    def reset(self, *, actor_id: str) -> KillSwitchState:
        self._assert_human(actor_id)
        with self._lock:
            self._state = KillSwitchState(active=False)
            return self._state

    def status(self) -> KillSwitchState:
        with self._lock:
            return KillSwitchState(**vars(self._state))

    def blocks(self, agent_id: str = "", task_id: str = "") -> bool:
        state = self.status()
        if not state.active:
            return False
        if state.scope == "global":
            return True
        if state.scope == f"task:{task_id}":
            return True
        return state.scope == f"agent:{agent_id}"


kill_switch = KillSwitch()
