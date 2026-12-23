"""Optional local Kairo voice service bridge (127.0.0.1:8765)."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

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

    @property
    def realtime_ws_url(self) -> str:
        """WebSocket URL for Kairo's full-duplex /v1/realtime endpoint."""
        ws_base = self.base_url.replace("http://", "ws://").replace("https://", "wss://")
        return f"{ws_base}/v1/realtime"

    async def list_voices(self) -> list[dict[str, object]]:
        """List available Kairo voice profiles, returning [] if disabled or offline."""
        if not self.enabled:
            return []
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"{self.base_url}/v1/voices")
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, list):
                    return data
                if isinstance(data, dict) and isinstance(data.get("voices"), list):
                    return data["voices"]
                return []
        except httpx.HTTPError:
            return []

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
        voice: str = "emma",
    ) -> bytes:
        """Synthesize speech using Kairo's /v1/audio/speech endpoint."""
        if not self.enabled:
            raise KairoBridgeError("Kairo voice integration is disabled.")
        clean_text = (
            text.replace("**", "")
            .replace("`", "")
            .replace("—", ", ")
            .replace("–", ", ")
            .strip()[:3800]
        )
        if not clean_text:
            raise KairoBridgeError("Cannot synthesize empty text.")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                target_voice = voice
                if voice.lower() == "emma":
                    voices = await self.list_voices()
                    for item in voices:
                        vid = str(item.get("id") or "")
                        vname = str(item.get("name") or item.get("label") or "")
                        if "emma" in vid.lower() or "emma" in vname.lower():
                            target_voice = vid or target_voice
                            break
                resp = await client.post(
                    f"{self.base_url}/v1/audio/speech",
                    json={"input": clean_text, "voice": target_voice, "response_format": "wav"},
                )
                if (
                    resp.status_code in {400, 404, 422, 500}
                    and target_voice != "hinglish_warm_female"
                ):
                    resp = await client.post(
                        f"{self.base_url}/v1/audio/speech",
                        json={
                            "input": clean_text,
                            "voice": "hinglish_warm_female",
                            "response_format": "wav",
                        },
                    )
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:300]
            raise KairoBridgeError(
                f"Kairo synthesis failed ({exc.response.status_code}): {detail}"
            ) from exc
        except httpx.HTTPError as exc:
            raise KairoBridgeError(f"Kairo synthesis failed: {exc}") from exc


class KairoProcessManager:
    """Starts and stops the local Kairo voice server alongside GhostClaw when enabled."""

    def __init__(
        self,
        *,
        bridge: KairoVoiceBridge,
        kairo_dir: Path,
        autostart: bool = True,
        popen_fn: Callable[..., subprocess.Popen[bytes]] | None = None,
    ) -> None:
        self.bridge = bridge
        self.kairo_dir = kairo_dir
        self.autostart = autostart
        self._popen = popen_fn or subprocess.Popen
        self._proc: subprocess.Popen[bytes] | None = None

    def build_command(self) -> list[str]:
        uv_bin = shutil.which("uv") or "uv"
        return [uv_bin, "--directory", str(self.kairo_dir), "run", "kairo", "serve"]

    async def ensure_running(self, *, wait_seconds: float = 12.0) -> bool:
        """Start Kairo if enabled, autostart=True, not already running, and kairo_dir exists."""
        if not self.bridge.enabled:
            return False
        if await self.bridge.health_check():
            return True
        if not self.autostart or not self.kairo_dir.is_dir():
            return False

        cmd = self.build_command()
        self._proc = self._popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        deadline = asyncio.get_running_loop().time() + wait_seconds
        while asyncio.get_running_loop().time() < deadline:
            if self._proc.poll() is not None:
                return False
            if await self.bridge.health_check():
                return True
            await asyncio.sleep(0.4)
        return await self.bridge.health_check()

    def stop(self) -> None:
        """Terminate only the Kairo process spawned by this manager."""
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
