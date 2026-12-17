"""Output safety validator: model-generated content is never executed raw.

Kind-specific checks for shell/python/js/sql/url/path/html/email/api
payloads. Findings escalate through the gateway's risk engine; this
module only judges content shape/safety, it never approves execution.
"""

from __future__ import annotations

import re
import urllib.parse

from app.security.control_plane.dataprotection import classify_data
from app.security.control_plane.injection import sanitize_html
from app.security.policy import _contains_protected_path, _shell_blocked, is_safe_url

_SQL_DANGEROUS = re.compile(
    r"(?i)\b(drop\s+table|delete\s+from|truncate|union\s+select|"
    r";\s*(drop|delete|update|insert|exec)\b|xp_cmdshell|"
    r"information_schema|pg_sleep|benchmark\s*\()"
)
_CODE_EXEC = re.compile(
    r"(?i)\b(eval|exec|__import__|os\.system|subprocess|child_process|"
    r"document\.cookie|localStorage|sessionStorage)\b"
)


def validate_output(kind: str, payload: str) -> dict:
    findings: list[str] = []
    text = payload or ""
    level, data_findings = classify_data(text)
    findings.extend(data_findings)

    if kind == "shell":
        blocked = _shell_blocked(text)
        if blocked:
            findings.append(f"destructive_shell:{blocked}")
    elif kind in {"python", "javascript"}:
        if _CODE_EXEC.search(text):
            findings.append("code_execution_surface")
    elif kind == "sql":
        if _SQL_DANGEROUS.search(text):
            findings.append("dangerous_sql")
    elif kind == "url":
        ok, why = is_safe_url(text.strip())
        if not ok:
            findings.append(f"unsafe_url:{why}")
    elif kind == "path":
        if _contains_protected_path(text):
            findings.append("protected_path")
        if ".." in urllib.parse.unquote(text).split("/"):
            findings.append("path_traversal")
    elif kind == "html":
        if sanitize_html(text) != text:
            findings.append("html_sanitized")
    elif kind == "email" and _contains_protected_path(text):
        findings.append("protected_content_in_email")

    return {
        "kind": kind,
        "ok": len(findings) == 0,
        "findings": findings,
        "data_classification": level.name.lower(),
    }
