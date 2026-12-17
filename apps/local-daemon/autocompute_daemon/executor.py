"""Daemon action execution: cloud ActionCommand -> local OS effect.

Flow: parse command -> local policy gate -> (takeover locked? drop) ->
OS adapter / terminal / Excel / Playwright -> redact observation ->
ActionResult back over the WebSocket.
"""

from __future__ import annotations

import logging
from typing import Any

from autocompute_protocol.messages import ActionCommand, ActionResult, ActionType

from autocompute_daemon.config import DaemonConfig
from autocompute_daemon.excel import build_excel
from autocompute_daemon.os_adapter.base import OSAdapter
from autocompute_daemon.os_adapter.takeover import TakeoverMonitor
from autocompute_daemon.perception import sanitize_observation
from autocompute_daemon.policy import check_locally
from autocompute_daemon.terminal import run_terminal

log = logging.getLogger("autocompute.daemon.executor")


class DaemonExecutor:
    def __init__(self, adapter: OSAdapter, *, config: DaemonConfig, monitor: TakeoverMonitor,
                 on_cursor=None) -> None:
        self.adapter = adapter
        self.config = config
        self.monitor = monitor
        self.workspace = config.workspace()
        # Optional callback(x, y, label) fired for every synthetic move/click
        # so Electron can render the visible agent cursor locally.
        self.on_cursor = on_cursor

    def _emit_cursor(self, x: int, y: int, label: str) -> None:
        if self.on_cursor is not None:
            try:
                self.on_cursor(x, y, label)
            except Exception as exc:  # noqa: BLE001 - cursor rendering must never break execution
                log.debug("cursor event emission failed: %s", exc)

    # -- helpers ------------------------------------------------------------
    def _observation(self, task_id: str) -> dict[str, Any]:
        obs = sanitize_observation(self.adapter.capture_observation().to_dict(task_id))
        return obs

    def _result(self, command: ActionCommand, success: bool, output: Any = None,
                error: str | None = None) -> ActionResult:
        return ActionResult(
            command_id=command.command_id, task_id=command.task_id,
            success=success, output=output, error=error,
            observation=self._observation(command.task_id) if success else None,  # type: ignore[arg-type]
        )

    # -- main entry -----------------------------------------------------------
    def execute(self, command: ActionCommand) -> ActionResult:
        args = command.args or {}
        obs_now = self.adapter.capture_observation()
        decision = check_locally(
            command.action, args,
            active_app=obs_now.active_app, window_title=obs_now.window_title,
            workspace_root=self.workspace,
        )
        if not decision.allowed:
            return self._result(command, False, error=f"local_policy:{decision.reason}")

        action = command.action
        try:
            if action == ActionType.CAPTURE_SCREEN:
                return self._result(command, True, output="screen_captured")
            if action == ActionType.OPEN_APPLICATION:
                self.adapter.open_application(str(args.get("appName") or args.get("app") or ""))
                return self._result(command, True, output=f"opened {args.get('appName')}")
            if action == ActionType.HID_MOVE:
                x, y = int(args.get("x", 0)), int(args.get("y", 0))
                self.monitor.note_synthetic_move(x, y)
                self._emit_cursor(x, y, "Moving")
                self.adapter.move_mouse(x, y)
                return self._result(command, True)
            if action == ActionType.HID_CLICK:
                x, y = int(args.get("x", 0)), int(args.get("y", 0))
                self.monitor.note_synthetic_move(x, y)
                self._emit_cursor(x, y, str(args.get("label") or "Clicking"))
                self.adapter.move_mouse(x, y)
                self.adapter.click(x, y, button=str(args.get("button") or "left"),
                                   double=bool(args.get("double")))
                return self._result(command, True)
            if action == ActionType.HID_TYPE:
                self.adapter.type_text(str(args.get("text") or ""))
                return self._result(command, True)
            if action == ActionType.HID_HOTKEY:
                self.adapter.hotkey(list(args.get("keys") or []))
                return self._result(command, True)
            if action == ActionType.HID_SCROLL:
                self.adapter.scroll(int(args.get("dx", 0)), int(args.get("dy", 0)))
                return self._result(command, True)
            if action == ActionType.TERMINAL_EXEC:
                res = run_terminal(str(args.get("command") or ""), workspace_root=self.workspace)
                return self._result(command, bool(res.get("success")), output=res.get("output"),
                                    error=res.get("error"))
            if action == ActionType.EXCEL_BUILD:
                path = build_excel(str(args.get("path") or "sheet.xlsx"),
                                   list(args.get("rows") or []),
                                   workspace_root=self.workspace,
                                   sheet_title=str(args.get("sheet_title") or "Sheet"))
                return self._result(command, True, output={"path": str(path)})
            if action == ActionType.CREATE_FILE:
                from autocompute_daemon.terminal import resolve_workspace_path

                target = resolve_workspace_path(str(args.get("path") or "output.txt"), self.workspace)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(args.get("content") or ""), encoding="utf-8")
                return self._result(command, True, output={"path": str(target)})
            if action in (ActionType.BROWSER_NAVIGATE, ActionType.BROWSER_EXTRACT):
                return self._browser(command, extract=action == ActionType.BROWSER_EXTRACT)
            return self._result(command, False, error=f"unsupported_action:{action.value}")
        except Exception as exc:
            log.exception("daemon execution failed for %s", command.command_id)
            return self._result(command, False, error=str(exc))

    def _browser(self, command: ActionCommand, *, extract: bool) -> ActionResult:
        """Playwright/Chrome-CDP browser step (lazy import, graceful skip)."""
        url = str((command.args or {}).get("url") or "")
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except Exception:  # noqa: BLE001
            return self._result(command, False, error="playwright_not_installed")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=20_000)
            if extract:
                rows = page.evaluate(
                    """() => Array.from(document.querySelectorAll('a')).slice(0, 20)
                        .map(a => ({title: a.innerText.trim().slice(0,120), url: a.href}))
                        .filter(r => r.title)"""
                )
                browser.close()
                return self._result(command, True, output=rows)
            title = page.title()
            browser.close()
            return self._result(command, True, output={"url": url, "title": title})
