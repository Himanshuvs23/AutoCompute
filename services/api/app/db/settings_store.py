"""Per-user application settings store (skills/plugins/voice/MCP/advanced).

Same factory pattern as the other stores: in-memory in dev, Postgres in
production. Settings are strictly scoped by `user_id`.
"""

from __future__ import annotations

import copy

from sqlalchemy.orm import Session

from app.db.models import UserSettingsRow
from app.db.session import make_sync_engine

SKILL_CATALOG = [
    {"id": "career-research", "label": "Career-page research", "description": "Open company career pages and extract openings."},
    {"id": "excel-builder", "label": "Excel builder", "description": "Build/verify .xlsx workbooks with openpyxl, then open in Excel."},
    {"id": "web-search", "label": "Web search", "description": "Live web search and source summaries."},
    {"id": "email-draft", "label": "Email drafting", "description": "Compose emails (sending always needs Tier-2 approval)."},
    {"id": "telegram-notify", "label": "Telegram notify", "description": "Send Telegram status messages (approval-gated)."},
    {"id": "terminal-workspace", "label": "Terminal (workspace)", "description": "Scoped PTY terminal inside ~/AIWorkspace."},
    {"id": "browser-hid", "label": "Browser + mouse/keyboard", "description": "CDP browser steps with tagged HID fallback on the Mac."},
    {"id": "voice-takeover", "label": "Voice commands", "description": "Ctrl+Space dictation + spoken 'stop' takeover."},
]

PLUGIN_CATALOG = [
    {"id": "playwright-browser", "label": "Playwright browser", "version": "builtin", "permissions": ["browser:read", "browser:navigate"]},
    {"id": "excel-native", "label": "Excel native (openpyxl)", "version": "builtin", "permissions": ["file:write:workspace"]},
    {"id": "macos-hid", "label": "macOS HID + takeover hook", "version": "builtin", "permissions": ["hid:synthetic", "screen:capture"]},
    {"id": "telegram", "label": "Telegram", "version": "builtin", "permissions": ["net:telegram"]},
    {"id": "parakeet-stt", "label": "Parakeet STT (local)", "version": "0.6B", "permissions": ["mic:record"]},
    {"id": "tts-say", "label": "Text-to-speech", "version": "builtin", "permissions": ["audio:speak"]},
]

DEFAULT_USER_SETTINGS: dict = {
    "skills": {s["id"]: True for s in SKILL_CATALOG},
    "plugins": {p["id"]: True for p in PLUGIN_CATALOG},
    "voice": {
        "min_hold_ms": 300,
        "auto_start_task": True,
        "tts_enabled": True,
        "stt_backend": "parakeet",
        "dictation_paste": True,
    },
    "mcp_servers": [],
    "advanced": {"agent_max_steps": 25, "workspace_root": "~/AIWorkspace"},
    "safety": {
        "block_sensitive_apps": True,
        "trash_only_delete": True,
        "confirm_financial_operations": True,
        "confirm_external_sends": True,
        "allow_app_installs": False,
        "allow_permanent_delete": False,
        "allow_elevated_terminal": False,
        "allow_sensitive_app_control": False,
    },
}


LOCKED_SAFETY = {
    "allow_app_installs": False,
    "allow_permanent_delete": False,
    "allow_elevated_terminal": False,
    "allow_sensitive_app_control": False,
    "confirm_financial_operations": True,
    "confirm_external_sends": True,
    "trash_only_delete": True,
}


def _enforce_locked_safety(settings: dict) -> dict:
    """Constitutional limits: locked safety keys cannot be weakened by
    user settings or by agent-originated updates (docs/constitution.md)."""
    safety = {**(settings.get("safety") or {}), **LOCKED_SAFETY}
    settings["safety"] = safety
    return settings


def _merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = copy.deepcopy(value)
    return out


def default_settings() -> dict:
    return {
        "settings": copy.deepcopy(DEFAULT_USER_SETTINGS),
        "skill_catalog": SKILL_CATALOG,
        "plugin_catalog": PLUGIN_CATALOG,
    }


class InMemorySettingsStore:
    def __init__(self) -> None:
        self._rows: dict[str, dict] = {}

    def get_for_user(self, user_id: str) -> dict:
        return _enforce_locked_safety(copy.deepcopy(self._rows.get(user_id) or DEFAULT_USER_SETTINGS))

    def update_for_user(self, user_id: str, patch: dict) -> dict:
        merged = _enforce_locked_safety(_merge(self.get_for_user(user_id), patch or {}))
        self._rows[user_id] = merged
        return copy.deepcopy(merged)


class PostgresSettingsStore:
    def __init__(self, database_url: str) -> None:
        self._engine = make_sync_engine(database_url)

    def get_for_user(self, user_id: str) -> dict:
        with Session(self._engine) as s:
            row = s.get(UserSettingsRow, user_id)
            if row is None or not row.settings:
                return copy.deepcopy(DEFAULT_USER_SETTINGS)
            return _merge(DEFAULT_USER_SETTINGS, row.settings)

    def update_for_user(self, user_id: str, patch: dict) -> dict:
        merged = _enforce_locked_safety(_merge(self.get_for_user(user_id), patch or {}))
        with Session(self._engine) as s:
            row = s.get(UserSettingsRow, user_id)
            if row is None:
                s.add(UserSettingsRow(user_id=user_id, settings=merged))
            else:
                row.settings = merged
            s.commit()
        return copy.deepcopy(merged)


_settings_store_cache = None


def get_user_settings_store():
    global _settings_store_cache
    if _settings_store_cache is not None:
        return _settings_store_cache
    from app.config import get_settings
    from app.db.session import init_db_sync

    settings = get_settings()
    if settings.use_in_memory_stores:
        _settings_store_cache = InMemorySettingsStore()
    else:
        init_db_sync(settings.database_url)
        _settings_store_cache = PostgresSettingsStore(settings.database_url)
    return _settings_store_cache
