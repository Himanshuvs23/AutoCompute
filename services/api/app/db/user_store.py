"""Postgres user store (sync engine — argon2 verify is CPU work anyway)."""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import UserRow
from app.db.session import make_sync_engine
from app.security import auth as auth_mod


class PostgresUserStore:
    def __init__(self, database_url: str) -> None:
        self._engine = make_sync_engine(database_url)

    def _to_user(self, row: UserRow) -> dict:
        return {"id": row.id, "email": row.email, "password_hash": row.password_hash}

    def get_by_email(self, email: str) -> dict | None:
        with Session(self._engine) as s:
            row = s.execute(select(UserRow).where(UserRow.email == email)).scalars().first()
            return self._to_user(row) if row else None

    def create_user(self, email: str, password: str, device_id: str | None = None) -> dict | None:
        """Create a user; returns None if the email already exists."""
        if self.get_by_email(email):
            return None
        row = UserRow(id=str(uuid.uuid4()), email=email,
                      password_hash=auth_mod.hash_password(password), device_id=device_id)
        with Session(self._engine) as s:
            s.add(row)
            s.commit()
            s.refresh(row)
            return self._to_user(row)

    def ensure_demo_user(self, email: str = "demo@autocompute.local",
                         password: str = "demo-password-123") -> dict:
        existing = self.get_by_email(email)
        if existing:
            return existing
        user_id = "user_" + hashlib.sha256(email.encode()).hexdigest()[:12]
        row = UserRow(id=user_id, email=email, password_hash=auth_mod.hash_password(password))
        with Session(self._engine) as s:
            s.add(row)
            s.commit()
            s.refresh(row)
            return self._to_user(row)

    def authenticate(self, email: str, password: str) -> dict | None:
        user = self.get_by_email(email)
        if not user or not auth_mod.verify_password(password, user["password_hash"]):
            return None
        return user
