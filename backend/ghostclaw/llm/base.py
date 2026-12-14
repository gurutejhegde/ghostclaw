"""Provider-agnostic LLM client abstractions and factory."""

from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from ghostclaw.config import Settings


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider fails or is misconfigured."""


class LLMResponse(BaseModel):
    """Normalized response from any LLM provider."""

    text: str
    model: str
    provider: str
    raw: dict[str, Any] | None = None


@runtime_checkable
class LLMClient(Protocol):
    """Protocol implemented by all GhostClaw LLM providers."""

    async def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        model: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse: ...

    async def complete_json(
        self,
        prompt: str,
        *,
        system: str = "",
        model: str | None = None,
    ) -> dict[str, Any]: ...

    async def health_check(self) -> bool: ...


def parse_json_payload(text: str) -> dict[str, Any]:
    """Extract a JSON object from raw LLM output (stripping markdown fences if present)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMProviderError(f"LLM did not return valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMProviderError("Expected a JSON object from LLM.")
    return data


def build_llm_client(settings: Settings) -> LLMClient:
    """Instantiate the configured LLM provider without hardcoding vendor details."""
    from ghostclaw.llm.gemini_provider import GeminiFreeLLMClient
    from ghostclaw.llm.mock_provider import MockLLMClient
    from ghostclaw.llm.ollama_provider import OllamaLLMClient
    from ghostclaw.llm.openai_compatible_provider import OpenAICompatibleLLMClient

    if settings.llm_provider == "mock":
        return MockLLMClient()
    if settings.llm_provider == "ollama":
        return OllamaLLMClient(
            base_url=settings.ollama_base_url,
            default_model=settings.ollama_model,
        )
    if settings.llm_provider == "gemini_free":
        if not settings.gemini_api_key:
            raise LLMProviderError(
                "GHOSTCLAW_GEMINI_API_KEY must be set when llm_provider='gemini_free'."
            )
        return GeminiFreeLLMClient(
            api_key=settings.gemini_api_key,
            default_model=settings.gemini_model,
        )
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleLLMClient(
            base_url=settings.openai_compatible_base_url,
            api_key=settings.openai_compatible_api_key,
            default_model=settings.openai_compatible_model,
        )
    raise LLMProviderError(f"Unsupported llm_provider: {settings.llm_provider}")
