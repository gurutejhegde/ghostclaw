"""Generic OpenAI-compatible LLM provider (Groq, OpenRouter, LM Studio, vLLM, etc.)."""

from __future__ import annotations

from typing import Any

import httpx

from ghostclaw.llm.base import LLMProviderError, LLMResponse, parse_json_payload


class OpenAICompatibleLLMClient:
    """Async client for any OpenAI /v1/chat/completions compatible endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        default_model: str = "llama-3.3-70b-versatile",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        model: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        target_model = model or self.default_model
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json={
                        "model": target_model,
                        "messages": messages,
                        "temperature": temperature,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"OpenAI-compatible request failed: {exc}") from exc

        choices = data.get("choices", [])
        text = choices[0].get("message", {}).get("content", "") if choices else ""
        return LLMResponse(
            text=text,
            model=target_model,
            provider="openai_compatible",
            raw=data,
        )

    async def complete_json(
        self,
        prompt: str,
        *,
        system: str = "",
        model: str | None = None,
    ) -> dict[str, Any]:
        json_prompt = f"{prompt}\n\nRespond ONLY with a valid JSON object."
        resp = await self.complete(json_prompt, system=system, model=model, temperature=0.1)
        return parse_json_payload(resp.text)

    async def health_check(self) -> bool:
        return bool(self.base_url)
