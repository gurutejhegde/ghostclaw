"""Unit tests for GhostClaw's provider-agnostic LLM layer."""

import pytest

from ghostclaw.config import Settings
from ghostclaw.llm import LLMProviderError, build_llm_client
from ghostclaw.llm.gemini_provider import GeminiFreeLLMClient
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.llm.ollama_provider import OllamaLLMClient


async def test_mock_llm_client_complete_and_json() -> None:
    client = MockLLMClient(
        responder=lambda p, s: '```json\n{"intent": "build_ghostclaw", "confident": true}\n```'
    )
    assert await client.health_check() is True
    resp = await client.complete("What is my goal?")
    assert resp.provider == "mock"
    parsed = await client.complete_json("Classify")
    assert parsed["intent"] == "build_ghostclaw"
    assert parsed["confident"] is True
    assert len(client.calls) == 2


def test_build_llm_client_factory() -> None:
    mock_client = build_llm_client(Settings(llm_provider="mock"))
    assert isinstance(mock_client, MockLLMClient)

    ollama_client = build_llm_client(Settings(llm_provider="ollama"))
    assert isinstance(ollama_client, OllamaLLMClient)

    with pytest.raises(LLMProviderError):
        build_llm_client(Settings(llm_provider="gemini_free", gemini_api_key=None))

    gemini_client = build_llm_client(
        Settings(llm_provider="gemini_free", gemini_api_key="test-key")
    )
    assert isinstance(gemini_client, GeminiFreeLLMClient)


async def test_ollama_offline_health_check_graceful() -> None:
    # Port 9 is discard/unreachable; health_check must return False without raising
    client = OllamaLLMClient(base_url="http://127.0.0.1:9")
    assert await client.health_check() is False
