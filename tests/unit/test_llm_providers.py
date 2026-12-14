"""Unit tests for GhostClaw's provider-agnostic LLM layer."""

import httpx
import pytest

from ghostclaw.cli import main as cli_main
from ghostclaw.config import Settings
from ghostclaw.llm import LLMProviderError, build_llm_client
from ghostclaw.llm.gemini_provider import GeminiFreeLLMClient
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.llm.ollama_provider import OllamaLLMClient
from ghostclaw.llm.openai_compatible_provider import OpenAICompatibleLLMClient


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

    oai_client = build_llm_client(
        Settings(
            llm_provider="openai_compatible",
            openai_compatible_base_url="https://example.local/v1",
            openai_compatible_api_key="test-key",
        )
    )
    assert isinstance(oai_client, OpenAICompatibleLLMClient)


async def test_openai_compatible_client_with_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-secret"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"status": "ready"}'}}]},
        )

    client = OpenAICompatibleLLMClient(
        base_url="https://api.example.com/v1",
        api_key="test-secret",
        default_model="test-model",
        transport=httpx.MockTransport(handler),
    )
    assert await client.health_check() is True
    data = await client.complete_json("Ping")
    assert data == {"status": "ready"}


def test_cli_doctor(monkeypatch, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")
    code = cli_main(["doctor"])
    assert code == 0
    out = capsys.readouterr().out
    assert "llm_provider=mock" in out
    assert "llm_healthy=True" in out


async def test_ollama_offline_health_check_graceful() -> None:
    # Port 9 is discard/unreachable; health_check must return False without raising
    client = OllamaLLMClient(base_url="http://127.0.0.1:9")
    assert await client.health_check() is False
