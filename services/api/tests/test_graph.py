from autocompute_protocol.messages import ActionCommand, ActionResult, ActionType
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.agent.graph import HumanTakeoverSignal, build_graph, pending_interrupt, thread_config


def _simulated_dispatcher(calls: list):
    async def dispatch(cmd: ActionCommand) -> ActionResult:
        calls.append((cmd.action.value, dict(cmd.args)))
        if cmd.action == ActionType.BROWSER_EXTRACT:
            return ActionResult(command_id=cmd.command_id, task_id=cmd.task_id, success=True,
                                output=[{"title": "Backend Engineer", "company": "Example Co",
                                         "location": "Remote", "url": "https://example.com/careers"}])
        return ActionResult(command_id=cmd.command_id, task_id=cmd.task_id, success=True,
                            output={"ok": True})
    return dispatch


async def test_career_to_excel_flow_completes():
    graph = build_graph(MemorySaver())
    calls: list = []
    cfg = thread_config("t-career", dispatcher=_simulated_dispatcher(calls))
    result = await graph.ainvoke({
        "user_id": "u1", "task_id": "t-career",
        "goal": "Open career pages of Example Co at https://example.com/careers and build an Excel sheet of openings",
        "max_steps": 25, "observations": [], "completed_actions": [],
        "step_index": 0, "milestone_idx": 0,
    }, config=cfg)
    assert pending_interrupt(result) is None
    assert result["control_state"] == "completed"
    actions = [c[0] for c in calls]
    assert "browser_navigate" in actions and "browser_extract" in actions
    assert "excel_build" in actions and "open_application" in actions


async def test_email_requires_approval_interrupt_then_resume():
    graph = build_graph(MemorySaver())
    calls: list = []
    cfg = thread_config("t-email", dispatcher=_simulated_dispatcher(calls))
    result = await graph.ainvoke({
        "user_id": "u1", "task_id": "t-email",
        "goal": "send email to hr@example.com about the interview",
        "max_steps": 25, "observations": [], "completed_actions": [],
        "step_index": 0, "milestone_idx": 0,
    }, config=cfg)
    intr = pending_interrupt(result)
    assert intr is not None and intr["kind"] == "approval_request"
    assert calls == []  # nothing dispatched before approval

    result2 = await graph.ainvoke(
        Command(resume={"approved": True, "approval_token": "tok-1"}), config=cfg)
    assert result2["control_state"] == "completed"
    assert [c[0] for c in calls] == ["send_email"]


async def test_human_takeover_interrupt_then_resume_reobserves():
    graph = build_graph(MemorySaver())
    state = {"navigate_attempts": 0}

    async def flaky_dispatcher(cmd: ActionCommand) -> ActionResult:
        if cmd.action == ActionType.BROWSER_NAVIGATE and state["navigate_attempts"] == 0:
            state["navigate_attempts"] += 1
            raise HumanTakeoverSignal()
        return ActionResult(command_id=cmd.command_id, task_id=cmd.task_id, success=True, output=[])

    cfg = thread_config("t-takeover", dispatcher=flaky_dispatcher)
    result = await graph.ainvoke({
        "user_id": "u1", "task_id": "t-takeover",
        "goal": "Open career pages https://example.com/careers and build Excel sheet",
        "max_steps": 25, "observations": [], "completed_actions": [],
        "step_index": 0, "milestone_idx": 0,
    }, config=cfg)
    intr = pending_interrupt(result)
    assert intr is not None and intr["kind"] == "human_takeover"

    result2 = await graph.ainvoke(Command(resume={"resume": True}), config=cfg)
    assert result2["control_state"] == "completed"


async def test_math_goal_completes():
    graph = build_graph(MemorySaver())
    calls: list = []
    cfg = thread_config("t-math", dispatcher=_simulated_dispatcher(calls))
    result = await graph.ainvoke({
        "user_id": "u1", "task_id": "t-math", "goal": "calculate 12 * 8",
        "max_steps": 25, "observations": [], "completed_actions": [],
        "step_index": 0, "milestone_idx": 0,
    }, config=cfg)
    assert result["control_state"] == "completed"
    assert calls[0][1]["expression"] == "12*8"
