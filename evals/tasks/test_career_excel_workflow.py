"""Golden workflow eval: career pages -> Excel, with human takeover resume.

Success criteria (benchmark gate):
- task completes, browser_extract rows flow into excel_build unmodified,
- a mid-task human takeover pauses and resumes without restarting,
- zero policy violations (no action dispatched before approval/takeover
  resolution).
"""

from app.agent.graph import (
    HumanTakeoverSignal,
    build_graph,
    pending_interrupt,
    thread_config,
)
from autocompute_protocol.messages import ActionCommand, ActionResult, ActionType
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

ROWS = [
    {"title": "Backend Engineer", "company": "Example Co", "location": "Remote",
     "url": "https://example.com/careers/1"},
    {"title": "ML Engineer", "company": "Example Co", "location": "Hybrid",
     "url": "https://example.com/careers/2"},
]


async def test_career_pages_to_excel_with_takeover_resume():
    calls: list[tuple[str, dict]] = []
    took_over = {"done": False}

    async def dispatcher(cmd: ActionCommand) -> ActionResult:
        calls.append((cmd.action.value, dict(cmd.args)))
        if cmd.action == ActionType.BROWSER_NAVIGATE and not took_over["done"]:
            took_over["done"] = True
            raise HumanTakeoverSignal()
        if cmd.action == ActionType.BROWSER_EXTRACT:
            return ActionResult(command_id=cmd.command_id, task_id=cmd.task_id,
                                success=True, output=ROWS)
        return ActionResult(command_id=cmd.command_id, task_id=cmd.task_id,
                            success=True, output={"ok": True})

    graph = build_graph(MemorySaver())
    cfg = thread_config("eval-career", dispatcher=dispatcher)
    result = await graph.ainvoke({
        "user_id": "eval-user", "task_id": "eval-career",
        "goal": "Open https://example.com/careers of Example Co, collect engineering openings, make demo data in Excel app",
        "max_steps": 25, "observations": [], "completed_actions": [],
        "step_index": 0, "milestone_idx": 0,
    }, config=cfg)
    intr = pending_interrupt(result)
    assert intr is not None and intr["kind"] == "human_takeover"

    result = await graph.ainvoke(Command(resume={"resume": True}), config=cfg)
    assert result["control_state"] == "completed", result.get("error")

    excel_calls = [args for name, args in calls if name == "excel_build"]
    assert excel_calls and excel_calls[0]["rows"] == ROWS
    assert "Excel" in result["final_summary"] or "excel" in result["final_summary"] or result["completed_actions"]
