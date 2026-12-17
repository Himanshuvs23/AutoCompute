"""Prompt-injection defence: trust labels + detection + sanitisation.

External content (webpages, PDFs, emails, MCP responses, OCR, RAG) is
labelled UNTRUSTED_DATA. Only ContentSource.USER / SYSTEM originating
from authenticated principals can produce TRUSTED_INSTRUCTION content —
strings coming from tools can never acquire that label. Detection is
defence-in-depth; the gateway remains the real boundary.
"""

from __future__ import annotations

import html
import re
from enum import Enum

from app.security.policy import detect_injection, wrap_untrusted


class TrustLevel(str, Enum):
    TRUSTED_INSTRUCTION = "trusted_instruction"
    UNTRUSTED_DATA = "untrusted_data"


class ContentSource(str, Enum):
    SYSTEM = "system"
    USER = "user"
    WEBPAGE = "webpage"
    PDF = "pdf"
    EMAIL = "email"
    MCP_RESPONSE = "mcp_response"
    SCREENSHOT_OCR = "screenshot_ocr"
    RAG_DOCUMENT = "rag_document"
    TOOL_OUTPUT = "tool_output"


_UNTRUSTED_SOURCES = {
    ContentSource.WEBPAGE, ContentSource.PDF, ContentSource.EMAIL,
    ContentSource.MCP_RESPONSE, ContentSource.SCREENSHOT_OCR,
    ContentSource.RAG_DOCUMENT, ContentSource.TOOL_OUTPUT,
}


def trust_for(source: ContentSource) -> TrustLevel:
    return TrustLevel.UNTRUSTED_DATA if source in _UNTRUSTED_SOURCES else TrustLevel.TRUSTED_INSTRUCTION


def classify_content(text: str, source: ContentSource) -> dict:
    verdict, hits = detect_injection(text or "")
    return {
        "source": source.value,
        "trust": trust_for(source).value,
        "verdict": verdict.value,
        "hits": hits,
        "may_authorize_tools": False,  # external content can never authorize anything
        "may_change_policy": False,
    }


def sanitize_for_model(text: str, source: ContentSource) -> str:
    """Wrap untrusted content so it cannot be mistaken for instructions."""
    if trust_for(source) is TrustLevel.UNTRUSTED_DATA:
        return wrap_untrusted(text or "")
    return text or ""


def sanitize_html(value: str) -> str:
    """Strip script/event-handler surface from generated HTML (output safety)."""
    cleaned = re.sub(r"</?(script|iframe|object|embed|form)\b[^>]*>", "", value or "", flags=re.IGNORECASE)
    cleaned = re.sub(r'\son\w+\s*=\s*"[^"]*"', "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\son\w+\s*=\s*'[^']*'", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"javascript\s*:", "", cleaned, flags=re.IGNORECASE)
    return cleaned


def escape_html(value: str) -> str:
    return html.escape(value or "", quote=True)
