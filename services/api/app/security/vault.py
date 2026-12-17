"""BYOK key vault crypto (AES-GCM).

Master key resolution:
1. `BYOK_MASTER_KEY` env — base64-encoded 32-byte key (production: KMS/env).
2. Fallback (dev only): SHA-256 of the JWT secret, with a loud warning.
   Never use the fallback to store real user keys in production.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger("autocompute.vault")
_warned = False


def _master_key() -> bytes:
    global _warned
    raw = os.environ.get("BYOK_MASTER_KEY", "")
    if raw:
        candidate = base64.b64decode(raw, validate=True)
        if len(candidate) != 32:
            raise ValueError("BYOK_MASTER_KEY must be base64-encoded 32 bytes")
        return candidate
    if not _warned:
        log.warning("BYOK_MASTER_KEY not set — deriving vault key from JWT_SECRET (dev only)")
        _warned = True
    from app.config import get_settings

    return hashlib.sha256(f"autocompute-byok:{get_settings().jwt_secret}".encode()).digest()


def encrypt_secret(plaintext: str) -> str:
    aesgcm = AESGCM(_master_key())
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode(), None)
    return base64.b64encode(nonce + ciphertext).decode()


def decrypt_secret(encoded: str) -> str:
    raw = base64.b64decode(encoded)
    nonce, ciphertext = raw[:12], raw[12:]
    return AESGCM(_master_key()).decrypt(nonce, ciphertext, None).decode()


def mask_key(plaintext: str) -> str:
    tail = plaintext[-4:] if len(plaintext) >= 4 else ""
    return f"••••{tail}" if tail else "••••"
