"""JWT auth + device-bound tokens. Passwords are hashed with argon2."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.config import get_settings

_ph = PasswordHasher()

# Demo/dev user store only when no DB is configured. Production: replace with
# the Postgres-backed user repository (see docs/hybrid-architecture.md) — the token
# contract (user_id claim + device binding) stays identical.
_DEMO_USERS: dict[str, dict] = {}


def hash_password(raw: str) -> str:
    return _ph.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, raw)
    except VerifyMismatchError:
        return False


def seed_demo_user(email: str = "demo@autocompute.local", password: str = "demo-password-123") -> dict:
    if email not in _DEMO_USERS:
        _DEMO_USERS[email] = {
            "id": "user_" + hashlib.sha256(email.encode()).hexdigest()[:12],
            "email": email,
            "password_hash": hash_password(password),
        }
    return _DEMO_USERS[email]


def authenticate(email: str, password: str) -> dict | None:
    user = _DEMO_USERS.get(email) or seed_demo_user(email, password) if email.startswith("demo@") else _DEMO_USERS.get(email)
    if not user or not verify_password(password, user["password_hash"]):
        return None
    return user


def create_access_token(*, user_id: str, email: str, device_id: str | None = None) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "email": email,
        "device_id": device_id,
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_token(token: str) -> dict:
    s = get_settings()
    return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])


def device_token_for(user_id: str, device_id: str) -> str:
    s = get_settings()
    payload = {
        "sub": user_id,
        "device_id": device_id,
        "kind": "device",
        "exp": datetime.now(UTC) + timedelta(days=30),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def register_user(email: str, password: str) -> dict | None:
    """Dev-mode registration into the in-memory demo store (None if exists)."""
    if email in _DEMO_USERS:
        return None
    user = {
        "id": "user_" + hashlib.sha256(email.encode()).hexdigest()[:12],
        "email": email,
        "password_hash": hash_password(password),
    }
    _DEMO_USERS[email] = user
    return user
