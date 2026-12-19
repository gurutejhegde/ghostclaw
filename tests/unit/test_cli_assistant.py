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

    inputs = iter(
        [
            "/help",
            "/status",
            "/discover python",
            "/project proj_alt",
            "/mode reason",
            "/nodes",
            "/approvals",
            "/recover",
            "/exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    # Default `ghostclaw` with no subcommand launches interactive assistant
    code = cli_main([])
    assert code == 0
    out = capsys.readouterr().out
    assert "/\\_/\\" in out  # GhostCat ASCII logo
    assert "GhostClaw" in out
    assert "[status] provider=mock healthy=True" in out
    assert "python3" in out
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


def test_cli_voice_audio_file_with_mocked_kairo(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")
    monkeypatch.setenv("GHOSTCLAW_KAIRO_ENABLED", "true")

    wav_path = tmp_path / "sample.wav"
    wav_path.write_bytes(b"RIFF....WAVE")

    async def fake_health(self) -> bool:
        return True

    async def fake_transcribe(self, audio_bytes: bytes, *, filename: str = "audio.wav") -> str:
        return "open firefox"

    async def fake_synthesize(self, text: str, *, voice: str = "hinglish_warm_female") -> bytes:
        return b""

    monkeypatch.setattr("ghostclaw.voice.kairo_bridge.KairoVoiceBridge.health_check", fake_health)
    monkeypatch.setattr("ghostclaw.voice.kairo_bridge.KairoVoiceBridge.transcribe", fake_transcribe)
    monkeypatch.setattr("ghostclaw.voice.kairo_bridge.KairoVoiceBridge.synthesize", fake_synthesize)

    code = cli_main(["voice", "--audio-file", str(wav_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "you (voice)> open firefox" in out
    assert "approve: /approve" in out


def test_cli_slash_completer_and_hero_rendering(capsys) -> None:
    from prompt_toolkit.completion import CompleteEvent
    from prompt_toolkit.document import Document
    from rich.console import Console

    from ghostclaw.cli_prompt import ChoiceOption, SlashCompleter, interactive_choose
    from ghostclaw.cli_ui import agent_route_for_turn, render_banner

    completer = SlashCompleter()
    items = list(completer.get_completions(Document("/re"), CompleteEvent()))
    names = [c.text for c in items]
    assert "/reason" in names
    assert "/recover" in names
    assert "/review" in names

    assert "ExecutionGate" in agent_route_for_turn("auto", "open firefox")
    assert "ReasoningPartner" in agent_route_for_turn("reason", "check plan")

    con = Console(width=110, highlight=False)
    render_banner(
        con,
        provider="gemini_free",
        project_id="proj_gc",
        mode="auto",
        pending_approvals=1,
        cat_mood="alert",
        kairo_ready=True,
    )
    out = capsys.readouterr().out
    assert "GhostClaw" in out
    assert "/\\_/\\" in out
    assert "1 pending" in out
    assert "kairo ready" in out

    # Non-TTY fallback returns None cleanly without hanging
    import asyncio

    picked = asyncio.run(
        interactive_choose("Pick", [ChoiceOption("a", "Option A")])
    )
    assert picked is None


def test_cli_top_level_with_kairo_flag(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")
    captured: dict[str, bool] = {}

    async def fake_run_chat_loop(*, settings=None, **kwargs) -> int:
        captured["kairo_enabled"] = bool(settings and settings.kairo_enabled)
        return 0

    monkeypatch.setattr("ghostclaw.cli_assistant.run_chat_loop", fake_run_chat_loop)
    code = cli_main(["--with-kairo"])
    assert code == 0
    assert captured["kairo_enabled"] is True


def test_cli_conversation_persist_and_resume(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")

    inputs = iter(["Hi hello", "/new", "/resume", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    code = cli_main([])
    assert code == 0
    out = capsys.readouterr().out
    assert "Started a new conversation thread." in out
    assert "[resumed]" in out
    assert "you> Hi hello" in out
