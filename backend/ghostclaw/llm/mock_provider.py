"""Deterministic mock LLM provider for offline unit and integration tests."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ghostclaw.llm.base import LLMResponse, parse_json_payload


class MockLLMClient:
    """Offline deterministic LLM client."""

    def __init__(
        self,
        responder: Callable[[str, str], str] | None = None,
    ) -> None:
        self._responder = responder
        self.calls: list[dict[str, Any]] = []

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
        self.calls.append({
            "prompt": prompt,
            "system": system,
            "messages": messages,
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
        })
        if self._responder is not None:
            text = self._responder(prompt, system)
        else:
            text = json.dumps({"summary": f"Mock response for: {prompt[:60]}"})
        return LLMResponse(
            text=text,
            model=model or "mock-1",
            provider="mock",
            raw={"mock": True},
        )

    async def complete_json(
        self,
        prompt: str,
        *,
        system: str = "",
        messages: list[dict[str, str]] | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        resp = await self.complete(
            prompt,
            system=system,
            messages=messages,
            model=model,
            temperature=0.0,
            max_tokens=max_tokens,
        )
        return parse_json_payload(resp.text)

    async def list_models(self) -> list[str]:
        return ["mock-1"]

    async def health_check(self) -> bool:
        return True
