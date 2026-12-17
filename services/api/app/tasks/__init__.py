"""In-memory task registry (dev). Production replaces this with the
Postgres-backed repository exposing the identical interface; all queries
are scoped by `user_id` (no cross-tenant reads)."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    HUMAN_TAKEOVER = "human_takeover"
    COMPLETED = "completed"
    ABORTED = "aborted"
    FAILED = "failed"


@dataclass
class TaskRecord:
    task_id: str
    user_id: str
    goal: str
    status: TaskStatus = TaskStatus.QUEUED
    control_state: str = "idle"
    step_index: int = 0
    milestone: str | None = None
    final_summary: str | None = None
    error: str | None = None
    events: list[dict] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "user_id": self.user_id,
            "goal": self.goal,
            "status": self.status.value,
            "control_state": self.control_state,
            "step_index": self.step_index,
            "milestone": self.milestone,
            "final_summary": self.final_summary,
            "error": self.error,
            "events": self.events[-50:],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class InMemoryTaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, TaskRecord] = {}

    async def create(self, *, user_id: str, goal: str) -> TaskRecord:
        task = TaskRecord(task_id=str(uuid.uuid4()), user_id=user_id, goal=goal)
        self._tasks[task.task_id] = task
        return task

    async def get(self, task_id: str, *, user_id: str) -> TaskRecord | None:
        task = self._tasks.get(task_id)
        if task is None or task.user_id != user_id:
            return None
        return task

    async def list_for_user(self, user_id: str) -> list[TaskRecord]:
        rows = [t for t in self._tasks.values() if t.user_id == user_id]
        return sorted(rows, key=lambda t: t.created_at, reverse=True)

    async def append_event(self, task_id: str, event: dict) -> None:
        task = self._tasks.get(task_id)
        if task:
            task.events.append(event)
            task.updated_at = time.time()

    async def save(self, record: TaskRecord) -> None:
        self._tasks[record.task_id] = record

    async def delete(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)


task_store = InMemoryTaskStore()
