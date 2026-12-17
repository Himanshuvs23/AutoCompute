"""BYOK key stores: in-memory (dev) and Postgres (production vault).

Plaintext keys exist only transiently in memory during a request; at rest
only the AES-GCM ciphertext + last-4 mask are stored. `get_for_user`
decrypts on demand for LLM routing and must never be logged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import ApiKeyRow
from app.db.session import make_sync_engine
from app.security.vault import decrypt_secret, encrypt_secret, mask_key

log = logging.getLogger("autocompute.keystore")

from app.security.providers import PROVIDER_BASE_URLS


@dataclass
class UserKeyConfig:
    provider: str
    api_key: str  # decrypted, transient — never persist/log this field
    key_last4: str = ""
    planner_model: str | None = None
    vision_model: str | None = None
    verifier_model: str | None = None
    base_url_override: str | None = None

    @property
    def base_url(self) -> str:
        if self.base_url_override:
            return self.base_url_override
        return PROVIDER_BASE_URLS.get(self.provider, PROVIDER_BASE_URLS["openrouter"])

    def masked(self) -> dict:
        return {
            "configured": True,
            "provider": self.provider,
            "key_masked": mask_key(self.api_key),
            "planner_model": self.planner_model,
            "vision_model": self.vision_model,
            "verifier_model": self.verifier_model,
        }


class InMemoryKeyStore:
    def __init__(self) -> None:
        self._rows: dict[str, dict] = {}

    def upsert(self, user_id: str, *, provider: str, api_key: str,
               planner_model: str | None = None, vision_model: str | None = None,
               verifier_model: str | None = None, base_url: str | None = None) -> UserKeyConfig:
        self._rows[user_id] = {
            "provider": provider,
            "encrypted_key": encrypt_secret(api_key),
            "key_last4": api_key[-4:] if len(api_key) >= 4 else "",
            "planner_model": planner_model,
            "vision_model": vision_model,
            "verifier_model": verifier_model,
            "base_url": base_url,
        }
        return self.get_for_user(user_id)  # type: ignore[return-value]

    def get_for_user(self, user_id: str) -> UserKeyConfig | None:
        row = self._rows.get(user_id)
        if not row:
            return None
        return UserKeyConfig(
            provider=row["provider"], api_key=decrypt_secret(row["encrypted_key"]),
            key_last4=row["key_last4"], planner_model=row["planner_model"],
            vision_model=row["vision_model"], verifier_model=row["verifier_model"],
            base_url_override=row.get("base_url"),
        )

    def delete(self, user_id: str) -> bool:
        return self._rows.pop(user_id, None) is not None


class PostgresKeyStore:
    def __init__(self, database_url: str) -> None:
        self._engine = make_sync_engine(database_url)

    def upsert(self, user_id: str, *, provider: str, api_key: str,
               planner_model: str | None = None, vision_model: str | None = None,
               verifier_model: str | None = None, base_url: str | None = None) -> UserKeyConfig:
        with Session(self._engine) as s:
            row = s.get(ApiKeyRow, user_id)
            if row is None:
                row = ApiKeyRow(user_id=user_id)
                s.add(row)
            row.provider = provider
            row.encrypted_key = encrypt_secret(api_key)
            row.key_last4 = api_key[-4:] if len(api_key) >= 4 else ""
            row.planner_model = planner_model
            row.vision_model = vision_model
            row.verifier_model = verifier_model
            row.base_url = base_url
            s.commit()
        return self.get_for_user(user_id)  # type: ignore[return-value]

    def get_for_user(self, user_id: str) -> UserKeyConfig | None:
        with Session(self._engine) as s:
            row = s.get(ApiKeyRow, user_id)
            if row is None:
                return None
            return UserKeyConfig(
                provider=row.provider, api_key=decrypt_secret(row.encrypted_key),
                key_last4=row.key_last4, planner_model=row.planner_model,
                vision_model=row.vision_model, verifier_model=row.verifier_model,
                base_url_override=row.base_url,
            )

    def delete(self, user_id: str) -> bool:
        with Session(self._engine) as s:
            row = s.get(ApiKeyRow, user_id)
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True


_key_store_cache = None


def get_key_store():
    """In-memory in dev; Postgres vault in production (cached singleton)."""
    global _key_store_cache
    if _key_store_cache is not None:
        return _key_store_cache
    from app.config import get_settings
    from app.db.session import init_db_sync

    settings = get_settings()
    if settings.use_in_memory_stores:
        _key_store_cache = InMemoryKeyStore()
    else:
        init_db_sync(settings.database_url)
        _key_store_cache = PostgresKeyStore(settings.database_url)
    return _key_store_cache
