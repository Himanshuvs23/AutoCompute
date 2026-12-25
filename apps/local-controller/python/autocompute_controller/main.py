"""Local controller CLI.

Usage (from repo root):
    .venv/bin/python -m autocompute_controller.main ping
    .venv/bin/python -m autocompute_controller.main permissions
    .venv/bin/python -m autocompute_controller.main capture-demo --out /tmp/shot.jpg
    .venv/bin/python -m autocompute_controller.main run --goal "open Calculator and type 7" --decider heuristic
    AUTOCOMPUTE_BYOK_API_KEY=... .venv/bin/python -m autocompute_controller.main run --goal "..." --decider model
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

from autocompute_controller.client import HelperError, SwiftHelperClient
from autocompute_controller.loop import GuiLoop
from autocompute_controller.model import DirectModelDecider, HeuristicDecider, resolve_provider_config


def default_helper_path() -> str:
    configured = os.environ.get("AUTOCOMPUTE_SWIFT_HELPER")
    if configured:
        return configured
    repo_root = Path(__file__).resolve().parents[4]
    for candidate in (
        repo_root / "apps/local-controller/swift/.build/debug/AutoComputeHelper",
        repo_root / "apps/local-controller/swift/.build/release/AutoComputeHelper",
        repo_root / "apps/local-controller/windows/out/win-x64/AutoComputeHelperWin.exe",
        repo_root / "apps/local-controller/windows/out/win-arm64/AutoComputeHelperWin.exe",
    ):
        if candidate.exists():
            return str(candidate)
    return str(repo_root / "apps/local-controller/swift/.build/debug/AutoComputeHelper")


def build_decider(kind: str, client: SwiftHelperClient):
    if kind == "heuristic":
        return HeuristicDecider()
    config = resolve_provider_config(client)
    if config is None:
        raise SystemExit(
            "No BYOK key found. Set AUTOCOMPUTE_BYOK_API_KEY (and optionally "
            "AUTOCOMPUTE_BYOK_BASE_URL/_MODEL), or store one in the Keychain "
            "via the Electron Settings UI (account: byok:<provider>)."
        )
    return DirectModelDecider(config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autocompute-controller")
    parser.add_argument("--helper", default=os.environ.get("AUTOCOMPUTE_SWIFT_HELPER") or default_helper_path(),
                        help="path to AutoComputeHelper binary")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ping")
    sub.add_parser("permissions")
    capture_cmd = sub.add_parser("capture-demo")
    capture_cmd.add_argument("--out", default=None,
                               help="optional explicit save path (default: ephemeral, nothing is written)")
    run_cmd = sub.add_parser("run")
    run_cmd.add_argument("--goal", default=None, help="task goal text")
    run_cmd.add_argument("--goal-file", default=None,
                         help="read the goal from this file instead (Electron writes it)")
    run_cmd.add_argument("--max-steps", type=int, default=25)
    run_cmd.add_argument("--decider", choices=["model", "heuristic"], default="model")
    run_cmd.add_argument("--dry-run", action="store_true", help="annotate intent but do not execute HID actions")
    run_cmd.add_argument("--voice", action="store_true",
                         help="enable Ctrl+Space hold-to-talk voice steering (Parakeet)")
    run_cmd.add_argument("--interactive-confirm", action="store_true",
                         help="prompt on the terminal before Tier-2 (financial/consequential) actions")
    args = parser.parse_args(argv)

    try:
        with SwiftHelperClient(args.helper) as client:
            if args.command == "ping":
                print(json.dumps(client.ping()))
            elif args.command == "permissions":
                print(json.dumps(client.permissions(), indent=2))
            elif args.command == "capture-demo":
                result = client.capture()
                if result.get("blocked_sensitive_app"):
                    print(json.dumps({"blocked_sensitive_app": True, "active_app": result.get("active_app")}, indent=2))
                    return 2
                raw = base64.b64decode(result.get("screenshot_b64") or "")
                saved = None
                if args.out:
                    Path(args.out).write_bytes(raw)
                    saved = args.out
                ax = client.ax_tree()
                print(json.dumps({
                    "saved": saved, "bytes": len(raw), "ephemeral": saved is None,
                    "active_app": result.get("active_app"),
                    "window_title": result.get("window_title"),
                    "ax_nodes": len(ax.get("nodes") or []),
                }, indent=2))
            elif args.command == "run":
                goal_text = args.goal
                if args.goal_file:
                    goal_text = Path(args.goal_file).expanduser().read_text(encoding="utf-8").strip()
                if not goal_text:
                    print(json.dumps({"error": "goal_required",
                                      "message": "provide --goal or --goal-file"}), file=sys.stderr)
                    return 1
                decider = build_decider(args.decider, client)

                def _terminal_confirmer(action, verdict) -> bool:
                    answer = input(f"[approval needed: {verdict.reason}] execute "
                                   f"{action.type} {action.label or ''}? [y/N] ")
                    return answer.strip().lower() in {"y", "yes"}

                loop = GuiLoop(
                    client, decider, max_steps=args.max_steps, execute=not args.dry_run,
                    confirmer=_terminal_confirmer if args.interactive_confirm else None,
                )
                if args.voice:
                    from autocompute_controller.voice_adapter import VoiceSteeringAdapter

                    adapter = VoiceSteeringAdapter(loop)
                    client.on_event = lambda event: (
                        adapter.on_talk_key(bool(event.get("ctrl")), bool(event.get("space_down")))
                        if event.get("type") == "talk_key" else None
                    )
                    print(json.dumps({"voice": "Ctrl+Space hold-to-talk armed (Parakeet)"}))
                outcome = loop.run(goal_text)
                print(json.dumps({
                    "status": outcome["status"], "summary": outcome["summary"],
                    "steps": [{"type": s["action"]["type"], "label": s["action"].get("label"),
                               "verified": s["verified"], "note": s.get("note")} for s in outcome["steps"]],
                }, indent=2))
                return 0 if outcome["status"] == "completed" else 1
    except HelperError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}), file=sys.stderr)
        return 1
    except FileNotFoundError:
        print(json.dumps({
            "error": "helper_not_found",
            "message": f"Swift helper not found at {args.helper} — build it with: "
                       "swift build --package-path apps/local-controller/swift",
        }), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
