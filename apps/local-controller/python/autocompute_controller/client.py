"""Swift helper client: JSON-lines request/response over stdio.

One reader thread demultiplexes responses (by `id`) from unsolicited
events (takeover/cursor/voice). Requests are synchronous from the
caller's perspective; events go to an optional callback and a queue the
control loop can poll for takeover signals.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import subprocess as _sp
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any, Self

log = logging.getLogger("autocompute.controller.client")


class HelperError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}".strip())
        self.code = code
        self.message = message


class SwiftHelperClient:
    def __init__(self, helper_path: str, *, on_event: Callable[[dict], None] | None = None) -> None:
        # Single-instance guard: two helpers starve ScreenCaptureKit.
        self._lockfile = "/tmp/autocompute-helper.lock"
        if os.path.exists(self._lockfile):
            try:
                with open(self._lockfile) as fh:
                    old_pid = int(fh.read().strip())
                try:
                    os.kill(old_pid, 0)
                    # Stale competitor: terminate it so capture works.
                    _sp.run(["pkill", "-f", "AutoComputeHelper"], check=False, capture_output=True, timeout=10)
                    time.sleep(0.5)
                except OSError as exc:
                    log.debug("stale helper lockfile ignored: %s", exc)
            except Exception as exc:  # noqa: BLE001
                log.debug("helper lockfile read failed: %s", exc)
        try:
            with open(self._lockfile, "w") as fh:
                fh.write(str(os.getpid()))
        except OSError:
            pass
        self.helper_path = helper_path
        self.on_event = on_event
        self.events: queue.Queue[dict] = queue.Queue(maxsize=64)
        self._pending: dict[str, queue.Queue[dict]] = {}
        self._lock = threading.Lock()
        self._closed = False
        self._proc = subprocess.Popen(
            [helper_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True, name="helper-reader")
        self._reader.start()

    # -- transport ---------------------------------------------------------
    def _read_loop(self) -> None:
        assert self._proc.stdout is not None
        while True:
            raw = self._proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                log.warning("helper non-JSON stdout: %s", line[:200])
                continue
            if "id" in obj:
                with self._lock:
                    bucket = self._pending.get(str(obj["id"]))
                if bucket is not None:
                    bucket.put(obj)
            else:
                try:
                    self.events.put_nowait(obj)
                except queue.Full:
                    try:
                        self.events.get_nowait()  # drop oldest
                    except queue.Empty:
                        pass
                    try:
                        self.events.put_nowait(obj)
                    except queue.Full:
                        pass
                if self.on_event is not None:
                    try:
                        self.on_event(obj)
                    except Exception:
                        log.debug("on_event callback failed", exc_info=True)

    def request(self, cmd: str, args: dict[str, Any] | None = None, *, timeout: float = 30.0) -> dict:
        if self._closed or self._proc.poll() is not None:
            raise HelperError("helper_exited", f"helper process is not running (rc={self._proc.poll()})")
        request_id = str(uuid.uuid4())
        bucket: queue.Queue[dict] = queue.Queue()
        with self._lock:
            self._pending[request_id] = bucket
        payload = json.dumps({"id": request_id, "cmd": cmd, "args": args or {}})
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.write((payload + "\n").encode())
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise HelperError("helper_exited", str(exc)) from exc
        try:
            response = bucket.get(timeout=timeout)
        except queue.Empty:
            raise HelperError("timeout", f"helper did not answer {cmd} within {timeout}s") from None
        finally:
            with self._lock:
                self._pending.pop(request_id, None)
        if not response.get("ok", False):
            raise HelperError(str(response.get("error") or "internal_error"),
                              str(response.get("message") or ""))
        return response.get("result") or {}

    # -- convenience wrappers ------------------------------------------------
    def ping(self) -> dict:
        return self.request("ping", timeout=10)

    def permissions(self) -> dict:
        return self.request("permissions", timeout=10)

    def capture(self, max_width: int = 1600) -> dict:
        return self.request("capture", {"max_width": max_width}, timeout=30)

    def ax_tree(self) -> dict:
        return self.request("ax_tree", {"max_nodes": 600, "max_depth": 8}, timeout=20)

    def list_apps(self) -> dict:
        return self.request("list_apps", timeout=10)

    def activate_app(self, *, bundle_id: str | None = None, name: str | None = None) -> dict:
        return self.request("activate_app", {"bundle_id": bundle_id, "name": name}, timeout=15)

    def annotate(self, x: float, y: float, width: float, height: float,
                 label: str = "", color: str = "green", duration_ms: int = 600) -> dict:
        return self.request("annotate", {
            "x": x, "y": y, "width": width, "height": height,
            "label": label, "color": color, "duration_ms": duration_ms,
        }, timeout=10)

    def close(self) -> None:
        self._closed = True
        try:
            if os.path.exists(self._lockfile):
                os.unlink(self._lockfile)
        except OSError:
            pass
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.terminate()
            self._proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            self._proc.kill()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
