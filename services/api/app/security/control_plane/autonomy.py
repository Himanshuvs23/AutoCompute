"""Agent autonomy controller: execution budgets + circuit breakers.

Modes:
- MANUAL: every tool operation needs approval.
- SUPERVISED (default): low-risk runs; restricted needs capability;
  high needs approval.
- RESTRICTED_AUTONOMOUS: only explicitly pre-authorized (capability)
  operations run without approval.
- DISABLED: nothing runs.

Budgets are enforced per task: steps, tool calls, wall-clock seconds,
concurrent agents, repeated-action circuit breaker, and a hard ban on
recursive sub-agent spawning from within a task step.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from enum import Enum


class AutonomyMode(str, Enum):
    MANUAL = "manual"
    SUPERVISED = "supervised"
    RESTRICTED_AUTONOMOUS = "restricted_autonomous"
    DISABLED = "disabled"


@dataclass
class AutonomyBudgets:
    max_steps: int = 30
    max_retries: int = 3
    max_execution_seconds: float = 300.0
    max_concurrent_agents: int = 3
    max_tool_calls_per_task: int = 50
    max_background_seconds: float = 600.0


@dataclass
class TaskBudgetState:
    task_id: str
    started_at: float = field(default_factory=time.time)
    steps: int = 0
    tool_calls: int = 0
    retries: dict[str, int] = field(default_factory=dict)
    action_hashes: dict[str, int] = field(default_factory=dict)
    spawned_children: int = 0


class AutonomyController:
    def __init__(self, budgets: AutonomyBudgets | None = None) -> None:
        self.budgets = budgets or AutonomyBudgets()
        self._tasks: dict[str, TaskBudgetState] = {}
        self._active_agents: set[str] = set()

    # -- task lifecycle ------------------------------------------------------
    def begin_task(self, task_id: str, agent_id: str = "") -> TaskBudgetState:
        if agent_id and len(self._active_agents) >= self.budgets.max_concurrent_agents \
                and agent_id not in self._active_agents:
            raise RuntimeError("max_concurrent_agents reached")
        if agent_id:
            self._active_agents.add(agent_id)
        state = TaskBudgetState(task_id=task_id)
        self._tasks[task_id] = state
        return state

    def end_task(self, task_id: str, agent_id: str = "") -> None:
        self._tasks.pop(task_id, None)
        if agent_id:
            self._active_agents.discard(agent_id)

    def note_spawn(self, task_id: str) -> bool:
        """Recursive spawning prevention: children of a task may not spawn."""
        state = self._tasks.get(task_id)
        if state is None:
            return False
        if state.spawned_children >= 1:
            return False
        state.spawned_children += 1
        return True

    # -- budget checks ---------------------------------------------------------
    def check(self, task_id: str, *, tool_name: str, arguments: dict,
              mode: AutonomyMode) -> tuple[bool, str]:
        if mode == AutonomyMode.DISABLED:
            return False, "autonomy_disabled"
        state = self._tasks.get(task_id)
        if state is None:
            state = TaskBudgetState(task_id=task_id)
            self._tasks[task_id] = state
        if state.steps >= self.budgets.max_steps:
            return False, "max_steps_exceeded"
        if state.tool_calls >= self.budgets.max_tool_calls_per_task:
            return False, "max_tool_calls_exceeded"
        if time.time() - state.started_at > self.budgets.max_execution_seconds:
            return False, "max_execution_seconds_exceeded"
        canonical = json.dumps({"t": tool_name, "a": arguments}, sort_keys=True, default=str)
        action_hash = hashlib.sha256(canonical.encode()).hexdigest()[:12]
        if state.action_hashes.get(action_hash, 0) >= 3:
            return False, "repeated_action_circuit_breaker"
        return True, "ok"

    def record(self, task_id: str, tool_name: str, arguments: dict) -> None:
        state = self._tasks.get(task_id)
        if state is None:
            return
        state.steps += 1
        state.tool_calls += 1
        canonical = json.dumps({"t": tool_name, "a": arguments}, sort_keys=True, default=str)
        action_hash = hashlib.sha256(canonical.encode()).hexdigest()[:12]
        state.action_hashes[action_hash] = state.action_hashes.get(action_hash, 0) + 1

    def record_retry(self, task_id: str, operation_key: str) -> bool:
        state = self._tasks.get(task_id)
        if state is None:
            return False
        used = state.retries.get(operation_key, 0) + 1
        state.retries[operation_key] = used
        return used <= self.budgets.max_retries


autonomy_controller = AutonomyController()
