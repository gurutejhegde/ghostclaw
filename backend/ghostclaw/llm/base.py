"""Provider-agnostic LLM client abstractions and factory."""

from __future__ import annotations

import json
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from ghostclaw.config import Settings

ProviderName = Literal["ollama", "gemini_free", "openai_compatible", "mock"]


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
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse: ...

    async def complete_json(
        self,
        prompt: str,
        *,
        system: str = "",
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]: ...

    async def health_check(self) -> bool: ...


@runtime_checkable
class VisionLLMClient(Protocol):
    """Optional protocol for multimodal providers when DOM/AT-SPI/OCR are insufficient."""

    async def complete_with_image(
        self,
        prompt: str,
        image_bytes: bytes,
        *,
        mime_type: str = "image/jpeg",
        system: str = "",
        model: str | None = None,
    ) -> dict[str, Any]: ...


def normalize_messages(
    prompt: str, messages: list[dict[str, str]] | None = None
) -> list[dict[str, str]]:
    """Build a normalized user/assistant message list preserving multi-turn history."""
    out: list[dict[str, str]] = []
    if messages:
        for item in messages:
            role = str(item.get("role", "user")).lower()
            content = str(item.get("content", "")).strip()
            if not content:
                continue
            if role not in {"user", "assistant", "system"}:
                role = "user"
            out.append({"role": role, "content": content})
    clean_prompt = prompt.strip()
    if clean_prompt:
        if not out or out[-1]["role"] != "user" or out[-1]["content"] != clean_prompt:
            out.append({"role": "user", "content": clean_prompt})
    return out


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


def default_model_for_provider(settings: Settings, provider: str) -> str:
    """Return the configured default model name for a provider."""
    if provider == "ollama":
        return settings.ollama_model
    if provider == "gemini_free":
        return settings.gemini_model
    if provider == "openai_compatible":
        return settings.openai_compatible_model
    if provider == "mock":
        return "mock-1"
    raise LLMProviderError(f"Unsupported llm_provider: {provider}")


def build_llm_client_for(
    settings: Settings,
    *,
    provider: str | None = None,
    model: str | None = None,
) -> LLMClient:
    """Build an LLM client for an explicit provider/model without silent fallback."""
    from ghostclaw.llm.gemini_provider import GeminiFreeLLMClient
    from ghostclaw.llm.mock_provider import MockLLMClient
    from ghostclaw.llm.ollama_provider import OllamaLLMClient
    from ghostclaw.llm.openai_compatible_provider import OpenAICompatibleLLMClient

    target_provider = provider or settings.llm_provider
    if target_provider == "mock":
        return MockLLMClient()
    if target_provider == "ollama":
        return OllamaLLMClient(
            base_url=settings.ollama_base_url,
            default_model=model or settings.ollama_model,
        )
    if target_provider == "gemini_free":
        if not settings.gemini_api_key:
            raise LLMProviderError(
                "GHOSTCLAW_GEMINI_API_KEY must be set when provider='gemini_free'."
            )
        return GeminiFreeLLMClient(
            api_key=settings.gemini_api_key,
            default_model=model or settings.gemini_model,
        )
    if target_provider == "openai_compatible":
        return OpenAICompatibleLLMClient(
            base_url=settings.openai_compatible_base_url,
            api_key=settings.openai_compatible_api_key,
            default_model=model or settings.openai_compatible_model,
        )
    raise LLMProviderError(f"Unsupported llm_provider: {target_provider}")


def build_llm_client(settings: Settings) -> LLMClient:
    """Instantiate the configured default LLM provider without hardcoding vendor details."""
    return build_llm_client_for(settings)
