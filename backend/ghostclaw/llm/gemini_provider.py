"""Optional Gemini Free Tier LLM provider."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from ghostclaw.llm.base import (
    LLMProviderError,
    LLMResponse,
    normalize_messages,
    parse_json_payload,
)


class GeminiFreeLLMClient:
    """Async client for Gemini REST API (user-supplied free-tier key)."""

    API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        *,
        api_key: str,
        default_model: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    @staticmethod
    def _to_gemini_contents(
        prompt: str, messages: list[dict[str, str]] | None = None
    ) -> list[dict[str, Any]]:
        normalized = normalize_messages(prompt, messages)
        contents: list[dict[str, Any]] = []
        for msg in normalized:
            role = "model" if msg["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})
        return contents or [{"role": "user", "parts": [{"text": prompt}]}]

    async def _post_with_retry(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds, transport=self._transport
                ) as client:
                    resp = await client.post(url, json=payload)
                    if resp.status_code in {429, 503} and attempt == 0:
                        await asyncio.sleep(0.6)
                        continue
                    resp.raise_for_status()
                    return dict(resp.json())
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                if exc.response.status_code in {429, 503} and attempt == 0:
                    await asyncio.sleep(0.6)
                    continue
                detail = exc.response.text[:300]
                raise LLMProviderError(
                    f"Gemini HTTP {exc.response.status_code}: {detail}"
                ) from exc
            except httpx.HTTPError as exc:
                raise LLMProviderError(f"Gemini request failed: {exc}") from exc
        raise LLMProviderError(f"Gemini request failed after retry: {last_exc}")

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
        target_model = (model or self.default_model).removeprefix("models/")
        gen_cfg: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            gen_cfg["maxOutputTokens"] = max_tokens

        payload: dict[str, Any] = {
            "contents": self._to_gemini_contents(prompt, messages),
            "generationConfig": gen_cfg,
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        url = f"{self.API_ROOT}/{target_model}:generateContent?key={self.api_key}"
        try:
            data = await self._post_with_retry(url, payload)
        except LLMProviderError as exc:
            raise LLMProviderError(f"'{target_model}': {exc}") from exc

        candidates = data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "".join(p.get("text", "") for p in parts)
        return LLMResponse(text=text, model=target_model, provider="gemini_free", raw=data)

    async def complete_json(
        self,
        prompt: str,
        *,
        system: str = "",
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        target_model = (model or self.default_model).removeprefix("models/")
        gen_cfg: dict[str, Any] = {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        }
        if max_tokens is not None:
            gen_cfg["maxOutputTokens"] = max_tokens

        payload: dict[str, Any] = {
            "contents": self._to_gemini_contents(prompt, messages),
            "generationConfig": gen_cfg,
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        url = f"{self.API_ROOT}/{target_model}:generateContent?key={self.api_key}"
        try:
            data = await self._post_with_retry(url, payload)
        except LLMProviderError as exc:
            raise LLMProviderError(f"'{target_model}': {exc}") from exc

        candidates = data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "".join(p.get("text", "") for p in parts)
        return parse_json_payload(text)

    async def list_models(self) -> list[str]:
        """Discover available generateContent models from Gemini API."""
        if not self.api_key:
            return []
        url = f"{self.API_ROOT}?key={self.api_key}"
        try:
            async with httpx.AsyncClient(
                timeout=8.0, transport=self._transport
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError:
            return []
        models: list[str] = []
        for item in data.get("models", []):
            methods = item.get("supportedGenerationMethods", [])
            name = str(item.get("name", "")).removeprefix("models/")
            if name and "generateContent" in methods:
                models.append(name)
        return sorted(set(models))

    async def health_check(self) -> bool:
        return bool(self.api_key)
