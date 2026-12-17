"""Network security manager: domain policy + redirect safety + SSRF.

Builds on `is_safe_url` (scheme/IP-literal/metadata checks) with domain
allow/block lists and per-hop redirect validation (SSRF via redirect
chains is a classic bypass — every hop is re-validated).
"""

from __future__ import annotations

import urllib.parse

from app.security.policy import is_safe_url

MAX_REDIRECTS = 5


def _host(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower()


def _matches(host: str, patterns: list[str]) -> bool:
    for pat in patterns:
        pat = pat.lower().strip()
        if not pat:
            continue
        if pat.startswith("*."):
            if host.endswith(pat[1:]):
                return True
        elif host == pat:
            return True
    return False


def validate_outbound_url(
    url: str,
    *,
    allowlist: list[str] | None = None,
    blocklist: list[str] | None = None,
) -> tuple[bool, str]:
    ok, why = is_safe_url(url)
    if not ok:
        return False, why
    host = _host(url)
    if blocklist and _matches(host, blocklist):
        return False, "domain_blocklisted"
    if allowlist and not _matches(host, allowlist):
        return False, "domain_not_allowlisted"
    return True, "ok"


def validate_redirect_chain(
    chain: list[str],
    *,
    allowlist: list[str] | None = None,
    blocklist: list[str] | None = None,
) -> tuple[bool, str]:
    """Validate an initial URL plus every redirect target in order."""
    if len(chain) - 1 > MAX_REDIRECTS:
        return False, "too_many_redirects"
    for url in chain:
        ok, why = validate_outbound_url(url, allowlist=allowlist, blocklist=blocklist)
        if not ok:
            return False, why
    return True, "ok"
