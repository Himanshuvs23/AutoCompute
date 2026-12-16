from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AutoCompute API"
    # LLM (OpenRouter speaks the OpenAI-compatible API)
    openai_api_key: str = ""
    openai_base_url: str = "https://openrouter.ai/api/v1"
    planner_model: str = "openai/gpt-4o-mini"
    vision_model: str = "openai/gpt-4o"
    verifier_model: str = "openai/gpt-4o-mini"
    fallback_models: str = (
        "openai/gpt-4o-mini,deepseek/deepseek-chat,meta-llama/llama-3.3-70b-instruct"
    )

    jwt_secret: str = Field(default="change-me-in-production-min-32-chars")
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24

    cors_origins: str = "http://localhost:5173,http://localhost:3000,app://autocompute"

    database_url: str = "postgresql+asyncpg://autocompute:autocompute@localhost:5432/autocompute"
    redis_url: str = "redis://localhost:6379/0"
    use_in_memory_stores: bool = True

    agent_max_steps: int = 25
    agent_event_tag: int = 0xA1A9E47
    workspace_root: str = "~/AIWorkspace"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def workspace_path(self) -> Path:
        return Path(self.workspace_root).expanduser().resolve()

    @property
    def fallback_model_list(self) -> list[str]:
        seen: list[str] = []
        for m in [self.planner_model, *[x.strip() for x in self.fallback_models.split(",")]]:
            if m and m not in seen:
                seen.append(m)
        return seen


@lru_cache
def get_settings() -> Settings:
    return Settings()
