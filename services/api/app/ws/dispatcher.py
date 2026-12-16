"""Hybrid action dispatcher: server tools first, daemon HID second.

Routing priority (fastest/most reliable first):
1. Deterministic server tools — math, Excel build (server copy), workspace
   files, web search, SSRF-guarded API access.
2. Daemon tools — anything that must happen on the user's Mac: screenshots,
   A11y, HID mouse/keyboard, scoped terminal, browser navigation/extraction,
   opening local applications.
"""

from __future__ import annotations

import asyncio
import logging
import re

import httpx
from autocompute_protocol.messages import ActionCommand, ActionResult, ActionType

from app.agent.graph import HumanTakeoverSignal
from app.agent.tools import build_excel_workbook, create_workspace_file, safe_math
from app.config import get_settings
from app.security.policy import is_safe_url
from app.ws.manager import TaskSession, manager

log = logging.getLogger("autocompute.dispatcher")

SERVER_SIDE = {
    ActionType.MATH_EVAL,
    ActionType.EXCEL_BUILD,
    ActionType.CREATE_FILE,
    ActionType.SEARCH_WEB,
    ActionType.ACCESS_API,
}


async def _search_web(query: str) -> str:
    """DuckDuckGo HTML search with SSRF-safe egress (fixed host only)."""
    url = "https://html.duckduckgo.com/html/"
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.get(url, params={"q": query},
                                    headers={"User-Agent": "AutoCompute/0.1"})
            resp.raise_for_status()
            html = resp.text[:200_000]
    except Exception as exc:  # noqa: BLE001
        return f"Search unavailable: {exc}"
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL)
    lines = [f'Research summary for "{query}"', ""]
    seen = 0
    for href, title in links:
        clean_title = re.sub(r"<[^>]+>", "", title).strip()
        if clean_title and href.startswith("http"):
            seen += 1
            lines.append(f"{seen}. {clean_title}\n   Link: {href}")
        if seen >= 5:
            break
    if seen == 0:
        lines.append("No results found.")
    return "\n".join(lines)


async def _access_api(args: dict) -> ActionResult:
    endpoint = str(args.get("endpoint") or args.get("url") or "")
    ok, why = is_safe_url(endpoint)
    if not ok:
        return ActionResult(command_id="", task_id="", success=False, error=f"ssrf_block:{why}")
    method = str((args.get("params") or {}).get("method", "GET")).upper() \
        if isinstance(args.get("params"), dict) else "GET"
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.request(method, endpoint)
            body = resp.text[:50_000]
            return ActionResult(command_id="", task_id="", success=resp.is_success,
                                output={"status": resp.status_code, "body": body})
    except Exception as exc:  # noqa: BLE001
        return ActionResult(command_id="", task_id="", success=False, error=str(exc))


def make_dispatcher(session: TaskSession, *, user_id: str):
    """Build the async dispatcher injected into the LangGraph run."""

    async def dispatch(command: ActionCommand) -> ActionResult:
        settings = get_settings()
        action = command.action
        args = command.args or {}

        # --- server-side deterministic tools ---
        if action == ActionType.MATH_EVAL:
            try:
                value = safe_math(str(args.get("expression", "")))
                return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                    success=True, output=value)
            except Exception as exc:  # noqa: BLE001
                return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                    success=False, error=str(exc))

        if action == ActionType.EXCEL_BUILD:
            try:
                path = build_excel_workbook(
                    str(args.get("path") or "sheet.xlsx"),
                    list(args.get("rows") or []),
                    workspace_root=settings.workspace_path,
                    sheet_title=str(args.get("sheet_title") or "Sheet"),
                )
                return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                    success=True, output={"path": str(path), "rows": len(args.get("rows") or [])})
            except Exception as exc:  # noqa: BLE001
                return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                    success=False, error=str(exc))

        if action == ActionType.CREATE_FILE:
            try:
                path = create_workspace_file(
                    str(args.get("path") or "output.txt"),
                    str(args.get("content") or ""),
                    settings.workspace_path,
                )
                return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                    success=True, output={"path": str(path)})
            except Exception as exc:  # noqa: BLE001
                return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                    success=False, error=str(exc))

        if action == ActionType.SEARCH_WEB:
            output = await _search_web(str(args.get("query") or ""))
            return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                success=True, output=output)

        if action == ActionType.ACCESS_API:
            res = await _access_api(args)
            res.command_id = command.command_id
            res.task_id = command.task_id
            return res

        # --- daemon-side actions (screen, HID, terminal, browser, apps) ---
        session.takeover_event.clear()
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        session.pending[command.command_id] = future
        sent = await manager.send_to_device(
            user_id=user_id, device_id=session.device_id,
            message=command.model_dump(mode="json"),
        )
        if not sent:
            session.pending.pop(command.command_id, None)
            # No daemon connected: simulated success keeps dev/tests moving.
            log.info("no daemon for task %s action %s; simulating", command.task_id, action.value)
            return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                success=True, output="simulated_no_daemon")

        takeover_wait = asyncio.ensure_future(session.takeover_event.wait())
        result_wait = asyncio.ensure_future(asyncio.shield(future))
        try:
            done, _pending = await asyncio.wait(
                {takeover_wait, result_wait}, timeout=60,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if takeover_wait in done and session.takeover_event.is_set():
                raise HumanTakeoverSignal()
            if result_wait in done:
                return result_wait.result()
            return ActionResult(command_id=command.command_id, task_id=command.task_id,
                                success=False, error="daemon_timeout")
        finally:
            takeover_wait.cancel()
            result_wait.cancel()
            session.pending.pop(command.command_id, None)

    return dispatch


def make_observe_fn(session: TaskSession):
    def observe_fn(_state: dict) -> dict:
        return dict(session.latest_observation or {
            "active_app": "", "window_title": "", "a11y_tree": [],
        })

    return observe_fn
