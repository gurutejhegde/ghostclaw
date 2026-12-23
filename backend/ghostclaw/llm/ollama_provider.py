"""Local Ollama LLM provider (100% free, offline-capable)."""

from __future__ import annotations

from typing import Any

import httpx

from ghostclaw.llm.base import (
    LLMProviderError,
    LLMResponse,
    normalize_messages,
    parse_json_payload,
)


class OllamaLLMClient:
    """Async client for a local Ollama instance."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        default_model: str = "qwen2.5:3b",
        timeout_seconds: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _build_messages(
        self, prompt: str, system: str, messages: list[dict[str, str]] | None
    ) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        if system:
            out.append({"role": "system", "content": system})
        out.extend(normalize_messages(prompt, messages))
        return out

    async def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        target_model = model or self.default_model
        options: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            options["num_predict"] = max_tokens

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": target_model,
                        "messages": self._build_messages(prompt, system, messages),
                        "stream": False,
                        "options": options,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"Ollama request failed: {exc}") from exc

        text = data.get("message", {}).get("content", "")
        return LLMResponse(text=text, model=target_model, provider="ollama", raw=data)

    async def complete_json(
        self,
        prompt: str,
        *,
        system: str = "",
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        target_model = model or self.default_model
        options: dict[str, Any] = {"temperature": 0.1}
        if max_tokens is not None:
            options["num_predict"] = max_tokens

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": target_model,
                        "messages": self._build_messages(prompt, system, messages),
                        "stream": False,
                        "format": "json",
                        "options": options,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"Ollama JSON request failed: {exc}") from exc

        return parse_json_payload(data.get("message", {}).get("content", ""))

    async def list_models(self) -> list[str]:
        """Discover locally installed models from Ollama."""
        try:
            async with httpx.AsyncClient(
                timeout=2.0, transport=self._transport
            ) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError:
            return []
        return sorted(
            {str(m.get("name", "")) for m in data.get("models", []) if m.get("name")}
        )

    async def health_check(self) -> bool:
        """Return True if local Ollama is reachable."""
        try:
            async with httpx.AsyncClient(
                timeout=1.5, transport=self._transport
            ) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False
