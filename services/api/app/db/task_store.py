"""Postgres task store (async) — same contract as InMemoryTaskStore."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TaskRow
from app.tasks import TaskRecord, TaskStatus


def _to_record(row: TaskRow) -> TaskRecord:
    return TaskRecord(
        task_id=row.task_id,
        user_id=row.user_id,
        goal=row.goal,
        status=TaskStatus(row.status),
        control_state=row.control_state,
        step_index=row.step_index or 0,
        milestone=row.milestone,
        final_summary=row.final_summary,
        error=row.error,
        events=list(row.events or []),
        created_at=row.created_at.timestamp() if isinstance(row.created_at, datetime) else 0.0,
        updated_at=row.updated_at.timestamp() if isinstance(row.updated_at, datetime) else 0.0,
    )


class PostgresTaskStore:
    def __init__(self, sessionmaker) -> None:
        self._factory = sessionmaker

    def _session(self) -> AsyncSession:
        return self._factory()  # type: ignore[return-value]

    async def create(self, *, user_id: str, goal: str) -> TaskRecord:
        import uuid

        task_id = str(uuid.uuid4())
        now = datetime.now(UTC)
        row = TaskRow(task_id=task_id, user_id=user_id, goal=goal, status="queued",
                      control_state="idle", step_index=0, events=[], created_at=now, updated_at=now)
        async with self._session() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _to_record(row)

    async def get(self, task_id: str, *, user_id: str) -> TaskRecord | None:
        stmt = select(TaskRow).where(TaskRow.task_id == task_id, TaskRow.user_id == user_id)
        async with self._session() as session:
            row = (await session.execute(stmt)).scalars().first()
            return _to_record(row) if row else None

    async def list_for_user(self, user_id: str) -> list[TaskRecord]:
        stmt = select(TaskRow).where(TaskRow.user_id == user_id).order_by(TaskRow.created_at.desc())
        async with self._session() as session:
            rows = (await session.execute(stmt)).scalars().all()
            return [_to_record(r) for r in rows]

    async def save(self, record: TaskRecord) -> None:
        """Persist mutated fields (status/summary/step) back to the row."""
        async with self._session() as session:
            row = await session.get(TaskRow, record.task_id)
            if row is None:
                return
            row.status = record.status.value
            row.control_state = record.control_state
            row.step_index = record.step_index
            row.milestone = record.milestone
            row.final_summary = record.final_summary
            row.error = record.error
            row.updated_at = datetime.now(UTC)
            await session.commit()

    async def append_event(self, task_id: str, event: dict) -> None:
        async with self._session() as session:
            row = await session.get(TaskRow, task_id)
            if row is None:
                return
            events = list(row.events or [])
            events.append(event)
            row.events = events[-200:]
            row.updated_at = datetime.now(UTC)
            await session.commit()

    async def delete(self, task_id: str) -> None:
        async with self._session() as session:
            await session.execute(delete(TaskRow).where(TaskRow.task_id == task_id))
            await session.commit()
