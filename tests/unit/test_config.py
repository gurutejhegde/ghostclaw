"""Smoke tests for GhostClaw configuration and CLI."""

from pathlib import Path

from ghostclaw import __version__
from ghostclaw.cli import main
from ghostclaw.config import Settings, get_settings


def test_default_settings_are_local_first() -> None:
    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert settings.llm_provider == "ollama"
    assert settings.observation_mode == "simulated"
    assert settings.allowed_watch_dirs == []
    assert settings.db_path == settings.data_dir / "ghostclaw.db"


def test_env_override_settings(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")
    settings = get_settings()
    assert settings.data_dir == tmp_path
    assert settings.db_path == tmp_path / "ghostclaw.db"
    assert settings.llm_provider == "mock"


def test_cli_version(capsys) -> None:
    code = main(["version"])
    assert code == 0
    captured = capsys.readouterr()
    assert __version__ in captured.out
