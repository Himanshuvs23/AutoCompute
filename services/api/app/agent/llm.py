"""LLM routing: LangChain ChatOpenAI against OpenAI / OpenRouter.

- Primary model from settings, automatic fallback chain on 404/429/5xx.
- Returns None when no API key is configured so the graph's deterministic
  heuristic reasoner (dev/test mode) takes over — production must set a key.
"""

from __future__ import annotations

import logging

from app.config import get_settings

log = logging.getLogger("autocompute.llm")


def get_chat_model(*, vision: bool = False):
    """Return a LangChain chat model or None (no key configured)."""
    s = get_settings()
    if not s.openai_api_key:
        return None
    from langchain_openai import ChatOpenAI

    model = s.vision_model if vision else s.planner_model
    return ChatOpenAI(
        model=model,
        api_key=s.openai_api_key,
        base_url=s.openai_base_url,
        temperature=0,
    )


def model_chain() -> list[str]:
    return get_settings().fallback_model_list


def llm_available() -> bool:
    return bool(get_settings().openai_api_key)
