"""Unit tests for Ghosty's Metrolist MCP bridge and natural music command routing."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.ghosty.commands import match_instant_command
from ghostclaw.ghosty.metrolist import (
    MetrolistMCPClient,
    MetrolistResult,
    MetrolistTool,
    build_tool_args,
    pick_tool,
)
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore


def test_match_instant_music_commands() -> None:
    assert match_instant_command("pause music").verb == "music_pause"  # type: ignore[union-attr]
    assert match_instant_command("next song").verb == "music_next"  # type: ignore[union-attr]
    assert match_instant_command("previous track").verb == "music_prev"  # type: ignore[union-attr]
    assert match_instant_command("what's playing").verb == "music_status"  # type: ignore[union-attr]
    assert match_instant_command("stop music").verb == "music_stop"  # type: ignore[union-attr]

    play = match_instant_command("Ghosty, play Daft Punk on metrolist")
    assert play is not None
    assert play.verb == "music_play"
    assert play.args["query"] == "Daft Punk"

    # Must not steal YouTube video commands
    vid = match_instant_command("play the video titled FastAPI Tutorial")
    assert vid is not None
    assert vid.verb == "open_video"

    # Natural filler words on playlist and song commands
    for phrase in (
        "play the playlist named liked-teju",
        "play my playlist called liked-teju",
        "play playlist titled liked-teju on metrolist",
    ):
        pl_cmd = match_instant_command(phrase)
        assert pl_cmd is not None and pl_cmd.verb == "music_playlist"
        assert pl_cmd.args["query"] == "liked-teju"

    song_cmd = match_instant_command("play the song named Believer")
    assert song_cmd is not None and song_cmd.verb == "music_play"
    assert song_cmd.args["query"] == "Believer"


def test_pick_tool_and_build_args() -> None:
    tools = [
        MetrolistTool(
            name="search_and_play",
            input_schema={"properties": {"query": {"type": "string"}}, "required": ["query"]},
        ),
        MetrolistTool(name="pause_playback"),
        MetrolistTool(name="skip_next"),
        MetrolistTool(name="get_now_playing"),
    ]
    t_play = pick_tool(tools, "play")
    assert t_play is not None and t_play.name == "search_and_play"
    assert build_tool_args(t_play, "Nujabes") == {"query": "Nujabes"}

    assert pick_tool(tools, "pause").name == "pause_playback"  # type: ignore[union-attr]
    assert pick_tool(tools, "next").name == "skip_next"  # type: ignore[union-attr]
    assert pick_tool(tools, "status").name == "get_now_playing"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_metrolist_client_unconfigured_and_call(monkeypatch) -> None:
    unconf = MetrolistMCPClient()
    res = await unconf.run_action("pause")
    assert res.ok is False and res.error == "not_configured"

    client = MetrolistMCPClient(url="http://127.0.0.1:8765/mcp", token="secret-token")
    assert client.is_configured is True
    assert client._headers() == {"Authorization": "Bearer secret-token"}

    async def _fake_with_session(fn):
        class _FakeSession:
            async def list_tools(self):
                return SimpleNamespace(
                    tools=[
                        SimpleNamespace(
                            name="pause",
                            description="Pause playback",
                            input_schema={},
                        )
                    ]
                )

            async def call_tool(self, name: str, args: dict):
                assert name == "pause"
                return SimpleNamespace(
                    is_error=False,
                    content=[SimpleNamespace(text="Playback paused.")],
                )

        return await fn(_FakeSession())

    monkeypatch.setattr(client, "_with_session", _fake_with_session)
    out = await client.run_action("pause")
    assert out.ok is True
    assert out.tool_name == "pause"
    assert out.summary == "Playback paused."


@pytest.mark.asyncio
async def test_service_routes_music_commands_to_metrolist(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "metrolist.db")
    await store.initialize()
    try:
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=MemoryAgent(store))
        calls: list[tuple[str, str | None]] = []

        class _FakeMetrolist:
            is_configured = True

            async def run_action(
                self, action: str, query: str | None = None
            ) -> MetrolistResult:
                calls.append((action, query))
                return MetrolistResult(ok=True, summary=f"Metrolist {action}: {query or 'ok'}")

        orch.ghosty.metrolist = _FakeMetrolist()  # type: ignore[assignment]
        await orch.ghosty.start(mode="live")

        r1 = await orch.ghosty.step("Ghosty, play Believer")
        assert r1.ok is True and "Believer" in r1.summary
        r2 = await orch.ghosty.step("pause music")
        assert r2.ok is True and "pause" in r2.summary
        assert calls == [("play", "Believer"), ("pause", None)]
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_metrolist_real_schema_search_then_play_and_controls(monkeypatch) -> None:
    import json

    client = MetrolistMCPClient(url="http://127.0.0.1:8766/mcp", token="tok")
    recorded: list[tuple[str, dict]] = []

    async def _fake_list_tools(refresh: bool = False):
        return [
            MetrolistTool(name="search_songs"),
            MetrolistTool(name="list_playlists"),
            MetrolistTool(name="play"),
            MetrolistTool(name="playback_control"),
            MetrolistTool(name="now_playing"),
        ]

    async def _fake_call_tool(name: str, args: dict):
        recorded.append((name, args))
        if name == "search_songs":
            return True, json.dumps(
                [{"video_id": "abc123", "title": "Believer", "artist": "Imagine Dragons"}]
            )
        if name == "list_playlists":
            return True, json.dumps([{"id": "pl_1", "name": "Workout Mix"}])
        if name == "now_playing":
            return True, json.dumps(
                {"is_playing": True, "title": "Believer", "artist": "Imagine Dragons"}
            )
        return True, "ok"

    monkeypatch.setattr(client, "list_tools", _fake_list_tools)
    monkeypatch.setattr(client, "_call_tool", _fake_call_tool)

    r_play = await client.run_action("play", "Believer")
    assert r_play.ok is True
    assert "Believer" in r_play.summary and "Imagine Dragons" in r_play.summary
    assert recorded[-2:] == [
        ("search_songs", {"query": "Believer", "limit": 5}),
        ("play", {"video_ids": ["abc123"]}),
    ]

    r_pl = await client.run_action("playlist", "workout")
    assert r_pl.ok is True and "Workout Mix" in r_pl.summary
    assert recorded[-1] == ("play", {"playlist_id": "pl_1"})

    r_pause = await client.run_action("pause")
    assert r_pause.ok is True
    assert recorded[-1] == ("playback_control", {"action": "pause"})

    r_np = await client.run_action("status")
    assert r_np.ok is True and r_np.summary == "Playing: Believer — Imagine Dragons."


def test_find_desktop_app_exec_strips_field_codes(tmp_path: Path) -> None:
    from ghostclaw.execution.app_controller import find_desktop_app_exec

    desk = tmp_path / "org.metrolist.desktop"
    desk.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Metrolist\n"
        "Exec=/opt/metrolist/metrolist --ozone-platform=wayland %U\n",
        encoding="utf-8",
    )
    argv = find_desktop_app_exec("metrolist", search_dirs=[tmp_path])
    assert argv == ["/opt/metrolist/metrolist", "--ozone-platform=wayland"]

    desk.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Metrolist\n"
        "Exec=/usr/bin/flatpak run --command=metrolist --file-forwarding "
        "com.metrolist.desktop @@u %u @@\n",
        encoding="utf-8",
    )
    flatpak_argv = find_desktop_app_exec("metrolist", search_dirs=[tmp_path])
    assert flatpak_argv == [
        "/usr/bin/flatpak",
        "run",
        "--command=metrolist",
        "--file-forwarding",
        "com.metrolist.desktop",
    ]


@pytest.mark.asyncio
async def test_service_open_metrolist_and_play_compound(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "launch_play.db")
    await store.initialize()
    try:
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=MemoryAgent(store))
        events: list[str] = []

        def _fake_launch() -> tuple[str, bool]:
            import time as _t

            events.append("launch")
            orch.ghosty._metrolist_launched_at = _t.monotonic()
            return "Launched Metrolist.", True

        class _FakeMetrolist:
            is_configured = True

            async def wait_until_ready(self, *, timeout_s: float = 8.0) -> bool:
                events.append("wait_ready")
                return True

            async def run_action(
                self, action: str, query: str | None = None
            ) -> MetrolistResult:
                events.append(f"{action}:{query}")
                return MetrolistResult(ok=True, summary=f"Playing {query}.")

        orch.ghosty._launch_metrolist = _fake_launch  # type: ignore[method-assign]
        orch.ghosty.metrolist = _FakeMetrolist()  # type: ignore[assignment]

        res = await orch.ghosty.step("hey ghosty open metrolist and play Believer", mode="live")
        assert res.ok is True
        assert events == ["launch", "wait_ready", "play:Believer"]
        assert "Launched Metrolist." in res.summary
        assert "Playing Believer." in res.summary
    finally:
        await store.close()
