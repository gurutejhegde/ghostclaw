"""Unit tests for Ghosty (capture, grammar, safety, CLI, and conversational routing)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.cli import ghosty_main
from ghostclaw.cli import main as cli_main
from ghostclaw.ghosty.capture import ChangeGate, FrameRing, capture_screen
from ghostclaw.ghosty.commands import match_instant_command, parse_command_line
from ghostclaw.ghosty.safety import assess_command_safety
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus


def test_capture_change_gate_and_frame_ring() -> None:
    img1, src = capture_screen(real=False)
    assert src == "simulated"
    gate = ChangeGate(threshold=1.5, heartbeat_s=10.0)
    keep1, changed1, _ = gate.check(img1, 100.0)
    assert keep1 is True
    assert changed1 is True

    # Identical frame within heartbeat is suppressed
    keep2, changed2, score2 = gate.check(img1, 101.0)
    assert keep2 is False
    assert changed2 is False
    assert score2 == 0.0

    ring = FrameRing(size=2)
    assert ring.seq == 0


def test_instant_commands_and_safety_gate() -> None:
    cmd = match_instant_command("Hey Ghosty, scroll down 2")
    assert cmd is not None
    assert cmd.verb == "scroll"
    assert assess_command_safety(cmd, mode="dry_run").decision == "allow"

    search_cmd = match_instant_command("Ghosty, search python fastapi")
    assert search_cmd is not None
    assert search_cmd.verb == "search_google"
    assert search_cmd.args["query"] == "python fastapi"

    yt_cmd = match_instant_command("search youtube for lo-fi beats")
    assert yt_cmd is not None
    assert yt_cmd.verb == "search_youtube"
    assert yt_cmd.args["query"] == "lo-fi beats"

    site_cmd = match_instant_command("open github")
    assert site_cmd is not None
    assert site_cmd.args["target"] == "https://github.com"

    dangerous = parse_command_line('type "rm -rf /"')
    assert dangerous is not None
    assert assess_command_safety(dangerous, mode="live").decision == "deny"

    close_cmd = parse_command_line("press ctrl+q")
    assert close_cmd is not None
    assert assess_command_safety(close_cmd, mode="live").decision == "confirm"

    assert assess_command_safety(cmd, mode="guide").decision == "deny"


@pytest.mark.asyncio
async def test_conversational_ghosty_activation_and_followups(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "ghosty.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=memory)

        # Ambiguous "do it" with no prior context asks for clarification
        amb = await orch.handle_user_message("Hey Ghosty, do it", project_id="proj_g")
        assert amb.epistemic_status == EpistemicStatus.UNKNOWN
        assert amb.clarification_questions

        # Explicit command activates Ghosty session
        res1 = await orch.handle_user_message("Ghosty, scroll down", project_id="proj_g")
        assert "ghosty" in res1.routed_to
        assert "scroll" in res1.reply

        # Follow-up WITHOUT repeating "Hey Ghosty" retains session context
        res2 = await orch.handle_user_message("continue", project_id="proj_g")
        assert "ghosty" in res2.routed_to
        assert "scroll" in res2.reply

        # Explain what Ghosty is doing
        res3 = await orch.handle_user_message("explain what you're doing", project_id="proj_g")
        assert "dry_run" in res3.reply

        # Stop cleanly
        res4 = await orch.handle_user_message("stop", project_id="proj_g")
        assert "stopped" in res4.reply.lower()
    finally:
        await store.close()


def test_cli_ghosty_entrypoint_and_subcommand(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("GHOSTCLAW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GHOSTCLAW_LLM_PROVIDER", "mock")

    assert ghosty_main(["--status"]) == 0
    out1 = capsys.readouterr().out
    assert "[ghosty] state=idle mode=dry_run" in out1

    assert cli_main(["ghosty", "--once", "scroll down"]) == 0
    out2 = capsys.readouterr().out
    assert "scroll" in out2


@pytest.mark.asyncio
async def test_ghosty_natural_language_llm_planner(tmp_path: Path) -> None:
    class SmartMockLLM(MockLLMClient):
        async def complete_json(self, prompt: str, *, system: str = "") -> dict:
            return {
                "command": 'open "calculator"',
                "say": "Opening Calculator for you.",
                "clarify": "",
            }

    store = IntentionGraphStore(tmp_path / "nl_ghosty.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        orch = CentralOrchestrator(llm=SmartMockLLM(), memory=memory)
        res = await orch.handle_user_message(
            "Hey Ghosty, could you please fire up my calculator?",
            project_id="proj_g",
        )
        assert "ghosty" in res.routed_to
        assert 'open "calculator"' in res.reply
    finally:
        await store.close()


def test_ghosty_narrator_and_coordinate_scaling() -> None:
    from ghostclaw.ghosty.narrator import narrate_action, sanitize_for_speech
    from ghostclaw.ghosty.perception import DisplayInfo, UIElement, scale_coordinates

    # Never speak raw JSON, coordinates, hex codes, or IDs
    assert sanitize_for_speech('{"ok": true, "x": 640}') == "Done."
    spoken = sanitize_for_speech("[dry_run] Clicked 640 360 at 0xC0 appr_123abc")
    assert "640" not in spoken
    assert "0xC0" not in spoken
    assert "appr_" not in spoken
    assert "dry_run" not in spoken

    assert narrate_action(verb="scroll", args={"dy": -360}, mode="live") == "Scrolled down."
    assert narrate_action(state="paused") == "Ghosty is paused. Say resume whenever you're ready."

    disp = DisplayInfo(width=2560, height=1440, scale=1.5, backend="cosmic-randr")
    assert scale_coordinates(100, 200, disp) == (150, 300)
    el = UIElement(index=1, role="push button", name="Send", x=100, y=50, width=80, height=40)
    assert el.center == (140, 70)


@pytest.mark.asyncio
async def test_ghosty_pause_resume_stop_exit_lifecycle(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "life.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=memory)
        g = orch.ghosty

        await g.start(mode="dry_run", project_id="proj_life")
        await g.step("scroll down")
        assert g.state == "running"
        assert g.last_command is not None

        paused = g.pause()
        assert paused.state == "paused"
        assert g.last_command is not None  # context preserved

        # While paused, steps are blocked until resumed
        blocked = await g.step("scroll up")
        assert blocked.ok is False
        assert blocked.state == "paused"

        resumed = await g.resume()
        assert resumed.state == "running"
        assert g.last_command is not None

        stopped = g.stop()
        assert stopped.state == "stopped"
        assert g.last_command is None
        assert g.active_task is None

        exited = g.exit_session()
        assert exited.state == "idle"
    finally:
        await store.close()
