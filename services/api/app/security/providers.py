"""BYOK provider catalog (20 providers).

Single source of truth for the Settings UI provider picker and for
server-side model routing. All listed endpoints speak (or are wrapped
behind) the OpenAI-compatible chat API except local runtimes, which are
also OpenAI-compatible by design.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    label: str
    base_url: str
    default_planner: str
    default_vision: str
    key_hint: str = ""
    docs_url: str = ""
    local: bool = False
    requires_custom_base_url: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "base_url": self.base_url,
            "default_planner": self.default_planner,
            "default_vision": self.default_vision,
            "key_hint": self.key_hint,
            "docs_url": self.docs_url,
            "local": self.local,
            "requires_custom_base_url": self.requires_custom_base_url,
        }


PROVIDERS: dict[str, ProviderPreset] = {
    p.id: p
    for p in [
        ProviderPreset("openrouter", "OpenRouter", "https://openrouter.ai/api/v1",
                       "openai/gpt-4o-mini", "openai/gpt-4o", "sk-or-…", "https://openrouter.ai/keys"),
        ProviderPreset("openai", "OpenAI", "https://api.openai.com/v1",
                       "gpt-4o-mini", "gpt-4o", "sk-…", "https://platform.openai.com/api-keys"),
        ProviderPreset("anthropic", "Anthropic (OpenAI-compatible)", "https://api.anthropic.com/v1",
                       "claude-haiku-4-5", "claude-sonnet-4-5", "sk-ant-…", "https://console.anthropic.com/settings/keys"),
        ProviderPreset("google", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
                       "gemini-2.5-flash", "gemini-2.5-pro", "AIza…", "https://aistudio.google.com/apikey"),
        ProviderPreset("groq", "Groq", "https://api.groq.com/openai/v1",
                       "llama-3.3-70b-versatile", "llama-3.2-90b-vision-preview", "gsk_…", "https://console.groq.com/keys"),
        ProviderPreset("deepseek", "DeepSeek", "https://api.deepseek.com/v1",
                       "deepseek-chat", "deepseek-chat", "sk-…", "https://platform.deepseek.com/api_keys"),
        ProviderPreset("mistral", "Mistral AI", "https://api.mistral.ai/v1",
                       "mistral-small-latest", "mistral-small-latest", "…", "https://console.mistral.ai/api-keys"),
        ProviderPreset("xai", "xAI (Grok)", "https://api.x.ai/v1",
                       "grok-4-fast", "grok-4-fast", "xai-…", "https://console.x.ai/team/default/api-keys"),
        ProviderPreset("cohere", "Cohere", "https://api.cohere.ai/compatibility/v1",
                       "command-a-03-2025", "command-a-03-2025", "…", "https://dashboard.cohere.com/api-keys"),
        ProviderPreset("together", "Together AI", "https://api.together.xyz/v1",
                       "meta-llama/Llama-3.3-70B-Instruct-Turbo", "meta-llama/Llama-3.2-90B-Vision-Instruct-Turbo",
                       "…", "https://api.together.ai/settings/api-keys"),
        ProviderPreset("fireworks", "Fireworks AI", "https://api.fireworks.ai/inference/v1",
                       "accounts/fireworks/models/llama-v3p3-70b-instruct", "accounts/fireworks/models/llama-v3p1-8b-instruct",
                       "fw_…", "https://fireworks.ai/api-keys"),
        ProviderPreset("perplexity", "Perplexity (Sonar)", "https://api.perplexity.ai",
                       "sonar", "sonar", "pplx-…", "https://www.perplexity.ai/settings/api"),
        ProviderPreset("cerebras", "Cerebras", "https://api.cerebras.ai/v1",
                       "llama-3.3-70b", "llama-3.3-70b", "csk-…", "https://cloud.cerebras.ai/platform/api-keys"),
        ProviderPreset("sambanova", "SambaNova", "https://api.sambanova.ai/v1",
                       "Meta-Llama-3.3-70B-Instruct", "Meta-Llama-3.3-70B-Instruct", "…", "https://cloud.sambanova.ai/apis"),
        ProviderPreset("huggingface", "Hugging Face Router", "https://router.huggingface.co/v1",
                       "meta-llama/Llama-3.3-70B-Instruct", "meta-llama/Llama-3.2-11B-Vision-Instruct",
                       "hf_…", "https://huggingface.co/settings/tokens"),
        ProviderPreset("azure-openai", "Azure OpenAI", "https://YOUR-RESOURCE.openai.azure.com/openai/v1",
                       "gpt-4o-mini", "gpt-4o", "…", "https://portal.azure.com/#blade/Microsoft_Azure_ProjectAIML",
                       requires_custom_base_url=True),
        ProviderPreset("ollama", "Ollama (local)", "http://localhost:11434/v1",
                       "llama3.1", "llama3.2-vision", "not required (use 'ollama')", "", local=True),
        ProviderPreset("lmstudio", "LM Studio (local)", "http://localhost:1234/v1",
                       "local-model", "local-model", "not required (use 'lmstudio')", "", local=True),
        ProviderPreset("openai-compatible", "Custom OpenAI-compatible", "https://your-endpoint.example.com/v1",
                       "your-model", "your-model", "…", "", requires_custom_base_url=True),
        ProviderPreset("custom", "Custom endpoint (advanced)", "http://localhost:8080/v1",
                       "your-model", "your-model", "…", "", requires_custom_base_url=True),
    ]
}

PROVIDER_BASE_URLS: dict[str, str] = {pid: p.base_url for pid, p in PROVIDERS.items()}


def list_providers() -> list[dict]:
    return [p.to_dict() for p in PROVIDERS.values()]
