"""Optional local Kairo voice service bridge (127.0.0.1:8765)."""

from __future__ import annotations

import httpx


class KairoBridgeError(RuntimeError):
    """Raised when Kairo voice service is disabled or unreachable."""


class KairoVoiceBridge:
    """Thin async client for the local Kairo voice platform."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8765",
        enabled: bool = False,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.enabled = enabled
        self.timeout_seconds = timeout_seconds

    async def health_check(self) -> bool:
        """Return True if Kairo is enabled and responding."""
        if not self.enabled:
            return False
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                resp = await client.get(f"{self.base_url}/health")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def transcribe(self, audio_bytes: bytes, *, filename: str = "audio.wav") -> str:
        """Transcribe audio using Kairo's OpenAI-compatible /v1/audio/transcriptions."""
        if not self.enabled:
            raise KairoBridgeError("Kairo voice integration is disabled.")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    f"{self.base_url}/v1/audio/transcriptions",
                    data={"model": "hinglish-balanced", "response_format": "json"},
                    files={"file": (filename, audio_bytes, "audio/wav")},
                )
                resp.raise_for_status()
                return str(resp.json().get("text", ""))
        except httpx.HTTPError as exc:
            raise KairoBridgeError(f"Kairo transcription failed: {exc}") from exc

    async def synthesize(
        self,
        text: str,
        *,
        voice: str = "hinglish_warm_female",
    ) -> bytes:
        """Synthesize speech using Kairo's /v1/audio/speech endpoint."""
        if not self.enabled:
            raise KairoBridgeError("Kairo voice integration is disabled.")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    f"{self.base_url}/v1/audio/speech",
                    json={"input": text, "voice": voice, "response_format": "wav"},
                )
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPError as exc:
            raise KairoBridgeError(f"Kairo synthesis failed: {exc}") from exc
