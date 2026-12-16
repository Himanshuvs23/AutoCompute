"""PII / secret redaction for screenshots & observation text (cloud mirror).

The local daemon redacts *before* upload; this is the second line of defence
for anything that was already captured or pasted by a user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("credit_card", re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[REDACTED_CARD]"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_SECRET]"),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{8,}", re.IGNORECASE), "[REDACTED_TOKEN]"),
    ("password_assign", re.compile(r"(?i)\b(password|passwd|pwd)\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_JWT]"),
    ("phone", re.compile(r"\b\+?\d[\d\s\-]{8,}\d\b"), "[REDACTED_NUMBER]"),
]


@dataclass
class RedactionResult:
    text: str
    redactions: int
    kinds: list[str]


def redact_text(text: str) -> RedactionResult:
    out = text or ""
    total = 0
    kinds: list[str] = []
    for name, pat, repl in PATTERNS:
        if "\\1" in repl:
            new_out, n = pat.subn(repl, out)
        else:
            new_out, n = pat.subn(lambda _m, _r=repl: _r, out)
        if n:
            total += n
            kinds.append(name)
            out = new_out
    return RedactionResult(text=out, redactions=total, kinds=kinds)
