"""Data Protection Engine: classification + secret/PII scanning.

Categories: PUBLIC < INTERNAL < CONFIDENTIAL < SECRET.
Secrets (API keys, passwords assignments, private keys, JWTs, card
numbers) classify as SECRET and must never leave to an external model
or destination. Reuses the redactor patterns as the detection core.
"""

from __future__ import annotations

import re
from enum import IntEnum

from app.security.redaction import PATTERNS


class DataClass(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    SECRET = 3


_SECRET_HINTS = re.compile(
    r"(?i)\b(password|passwd|secret|api[_ ]?key|access[_ ]?token|"
    r"private[_ ]?key|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|client[_ ]?secret)\b"
)
_CONFIDENTIAL_HINTS = re.compile(
    r"(?i)\b(ssn|social security|passport|bank account|routing number|"
    r"credit card|salary|medical record|diagnosis)\b"
)


def classify_data(text: str) -> tuple[DataClass, list[str]]:
    findings: list[str] = []
    level = DataClass.PUBLIC
    blob = text or ""
    for name, pattern, _repl in PATTERNS:
        if pattern.search(blob):
            findings.append(name)
            # credential-shaped findings are SECRET; contact/PII are CONFIDENTIAL
            level = max(level, DataClass.SECRET if name in {
                "api_key_sk", "bearer", "password_assign", "aws_key", "jwt",
            } else DataClass.CONFIDENTIAL)
    if _SECRET_HINTS.search(blob):
        findings.append("secret_keyword")
        level = max(level, DataClass.SECRET)
    if _CONFIDENTIAL_HINTS.search(blob):
        findings.append("confidential_keyword")
        level = max(level, DataClass.CONFIDENTIAL)
    return level, findings


def scan_outbound(text: str, *, destination: str = "") -> tuple[bool, DataClass, list[str]]:
    """Decide whether text may leave to an external destination.

    SECRET content is always blocked. CONFIDENTIAL is blocked for
    external (non-local) destinations.
    """
    level, findings = classify_data(text)
    if level == DataClass.SECRET:
        return False, level, findings
    external = destination and not destination.startswith(("localhost", "127.0.0.1", "local"))
    if level == DataClass.CONFIDENTIAL and external:
        return False, level, findings
    return True, level, findings
