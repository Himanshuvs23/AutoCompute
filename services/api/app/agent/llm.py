"""LLM routing: per-user BYOK keys first, shared env key second.

Resolution order for a task's user:
1. User's BYOK vault entry (provider + their key + their chosen models)
2. Server env key (`OPENAI_API_KEY`) with the configured model chain
3. None → the graph's deterministic heuristic reasoner (dev/tests)

Clients are cached per (provider, model, key-fingerprint) so key rotation
takes effect immediately. Keys are never logged.
"""

from __future__ import annotations

import hashlib
import logging
import time

from app.config import get_settings

log = logging.getLogger("autocompute.llm")

_client_cache: dict[str, object] = {}
_config_cache: dict[str, tuple[float, object]] = {}
CONFIG_TTL_SECONDS = 60.0


def _get_user_key_config(user_id: str):
    """Decrypted BYOK config, cached 60s per user (invalidated on save/delete)."""
    cached = _config_cache.get(user_id)
    if cached is not None and cached[0] > time.monotonic():
        return cached[1]
    from app.db.key_store import get_key_store

    cfg = get_key_store().get_for_user(user_id)
    _config_cache[user_id] = (time.monotonic() + CONFIG_TTL_SECONDS, cfg)
    return cfg


def invalidate_user_key_cache(user_id: str) -> None:
    _config_cache.pop(user_id, None)


def _fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()[:12]


def resolve_for_user(user_id: str | None = None, *, vision: bool = False,
                     verifier: bool = False) -> tuple[str, str, str] | None:
    """Return (model, api_key, base_url) for this user/role, or None."""
    s = get_settings()
    if user_id:
        try:
            cfg = _get_user_key_config(user_id)
        except Exception as exc:  # noqa: BLE001 - vault must never crash routing
            log.warning("BYOK lookup failed for user: %s", exc)
            cfg = None
        if cfg is not None:
            model = (cfg.vision_model if vision else cfg.verifier_model if verifier
                     else cfg.planner_model)
            if not model:
                model = s.vision_model if vision else s.verifier_model if verifier else s.planner_model
            return model, cfg.api_key, cfg.base_url
    if s.openai_api_key:
        model = s.vision_model if vision else s.verifier_model if verifier else s.planner_model
        return model, s.openai_api_key, s.openai_base_url
    return None


def get_chat_model(*, vision: bool = False, verifier: bool = False, user_id: str | None = None):
    """Return a LangChain chat model for this user/role, or None."""
    resolved = resolve_for_user(user_id, vision=vision, verifier=verifier)
    if resolved is None:
        return None
    model, api_key, base_url = resolved
    cache_key = f"{base_url}|{model}|{_fingerprint(api_key)}"
    cached = _client_cache.get(cache_key)
    if cached is not None:
        return cached
    from langchain_openai import ChatOpenAI

    client = ChatOpenAI(model=model, api_key=api_key, base_url=base_url, temperature=0)
    _client_cache[cache_key] = client
    return client


def model_chain() -> list[str]:
    return get_settings().fallback_model_list


def llm_available(user_id: str | None = None) -> bool:
    return resolve_for_user(user_id) is not None
