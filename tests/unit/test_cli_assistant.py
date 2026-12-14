"""Unit tests for GhostClaw CLI & voice assistant."""

from pathlib import Path

from ghostclaw.cli import main as cli_main


def test_cli_chat_once_with_mock_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")

    code = cli_main(
        ["chat", "--project", "proj_cli", "--mode", "onboard", "--once", "Build GhostClaw CLI"]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "[confirmed]" in out


def test_cli_chat_interactive_slash_commands(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")

    inputs = iter(["/project proj_alt", "/mode reason", "/nodes", "/approvals", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    code = cli_main(["chat"])
    assert code == 0
    out = capsys.readouterr().out
    assert "[scope] project_id=proj_alt" in out
    assert "[mode] reason" in out
    assert "[graph] No nodes for project 'proj_alt'." in out
    assert "[approvals] No pending approvals." in out


def test_cli_voice_graceful_when_kairo_disabled(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_KAIRO_ENABLED", "false")

    code = cli_main(["voice"])
    assert code == 1
    out = capsys.readouterr().out
    assert "Kairo voice service is disabled or offline" in out
