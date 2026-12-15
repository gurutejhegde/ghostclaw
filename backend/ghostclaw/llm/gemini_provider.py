"""Optional Gemini Free Tier LLM provider."""

from __future__ import annotations

from typing import Any

import httpx

from ghostclaw.llm.base import LLMProviderError, LLMResponse, parse_json_payload


class GeminiFreeLLMClient:
    """Async client for Gemini REST API (user-supplied free-tier key)."""

    API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        *,
        api_key: str,
        default_model: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
    ) -> None:
        self.api_key = api_key
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds

    async def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        model: str | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        target_model = (model or self.default_model).removeprefix("models/")
        payload: dict[str, Any] = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        url = f"{self.API_ROOT}/{target_model}:generateContent?key={self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:300]
            raise LLMProviderError(
                f"Gemini HTTP {exc.response.status_code} for '{target_model}': {detail}"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        candidates = data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "".join(p.get("text", "") for p in parts)
        return LLMResponse(text=text, model=target_model, provider="gemini_free", raw=data)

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
        return bool(self.api_key)
