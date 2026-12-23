"""Configuration for GhostClaw (local-first, provider-agnostic)."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_prefix="GHOSTCLAW_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local-first storage
    data_dir: Path = Field(
        default_factory=lambda: Path.home() / ".local" / "share" / "ghostclaw",
        description="Base directory for GhostClaw SQLite DB and local artifacts.",
    )
    db_filename: str = "ghostclaw.db"

    # Server
    host: str = "127.0.0.1"
    port: int = 8420

    # Provider-agnostic LLM settings (100% free defaults)
    llm_provider: Literal["ollama", "gemini_free", "openai_compatible", "mock"] = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_reasoning_model: str = "qwen2.5:7b"

    # Optional free-tier cloud API (never assumed free without user verification)
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"

    # Generic OpenAI-compatible API (Groq, OpenRouter, LM Studio, vLLM, etc.)
    openai_compatible_base_url: str = "https://api.groq.com/openai/v1"
    openai_compatible_api_key: str | None = None
    openai_compatible_model: str = "llama-3.3-70b-versatile"

    # Optional Kairo Voice Service (/home/gurutejhegde/projects/voice)
    kairo_base_url: str = "http://127.0.0.1:8765"
    kairo_enabled: bool = False
    kairo_autostart: bool = True
    kairo_dir: Path = Field(
        default_factory=lambda: Path.home() / "projects" / "voice",
        description="Local path to the Kairo voice project for auto-start.",
    )

    # Optional Metrolist Music MCP Server (note: default port 8765 conflicts with Kairo)
    metrolist_mcp_url: str | None = None
    metrolist_mcp_token: str | None = None
    metrolist_launch_cmd: str | None = None

    # Observation safety defaults (explicit opt-in required)
    observation_mode: Literal["simulated", "real"] = "simulated"
    allowed_watch_dirs: list[Path] = Field(default_factory=list)

    # Safe notes & command manifest
    notes_dir: Path = Field(
        default_factory=lambda: Path.home() / "Notes" / "GhostClaw",
        description="Dedicated directory for GhostClaw-managed Markdown notes.",
    )
    commands_manifest_path: Path = Field(
        default_factory=lambda: Path.home() / ".config" / "ghostclaw" / "commands.json",
        description="Allowlisted command manifest JSON file.",
    )

    @property
    def db_path(self) -> Path:
        """Full path to the centralized SQLite Intention Graph database."""
        return self.data_dir / self.db_filename


def get_settings() -> Settings:
    """Return a fresh Settings instance."""
    return Settings()
