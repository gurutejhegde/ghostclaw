"""Unit tests for Ghosty's strict desktop driver and environment doctor."""

from __future__ import annotations

from types import SimpleNamespace

from ghostclaw.ghosty.commands import GhostyCommand
from ghostclaw.ghosty.desktop_driver import _combo_to_ydotool_args, execute_linux_command
from ghostclaw.ghosty.doctor import diagnose_ghosty_env
from ghostclaw.ghosty.perception import DesktopSnapshot, DisplayInfo


def test_combo_to_ydotool_args() -> None:
    seq = _combo_to_ydotool_args("ctrl+t")
    assert seq == ["29:1", "20:1", "20:0", "29:0"]
    assert _combo_to_ydotool_args("unknown_key_xyz") is None


def test_desktop_driver_reports_nonzero_exit_as_failure(monkeypatch) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setattr(
        "shutil.which",
        lambda name: f"/usr/bin/{name}" if name in {"ydotool", "xdotool"} else None,
    )
    monkeypatch.setattr(
        "ghostclaw.ghosty.desktop_driver.subprocess.run",
        lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="permission denied"),
    )

    snap = DesktopSnapshot(display=DisplayInfo(width=1920, height=1080, scale=1.0))
    res = execute_linux_command(GhostyCommand("press", {"combo": "ctrl+t"}, "press ctrl+t"), snap)
    assert res.ok is False
    assert "permission denied" in res.message


def test_desktop_driver_ydotool_scroll_and_press_success(monkeypatch) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setattr(
        "shutil.which",
        lambda name: "/usr/bin/ydotool" if name == "ydotool" else None,
    )
    calls: list[list[str]] = []

    def _fake_run(argv, **kw):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("ghostclaw.ghosty.desktop_driver.subprocess.run", _fake_run)
    snap = DesktopSnapshot(display=DisplayInfo(width=1920, height=1080, scale=1.0))

    r_scroll = execute_linux_command(
        GhostyCommand("scroll", {"x": 640, "y": 360, "dx": 0, "dy": -360}, "scroll 640 360 0 -360"),
        snap,
    )
    assert r_scroll.ok is True and r_scroll.backend == "ydotool"
    assert "--wheel" in calls[0]

    r_press = execute_linux_command(
        GhostyCommand("press", {"combo": "ctrl+r"}, "press ctrl+r"),
        snap,
    )
    assert r_press.ok is True and r_press.backend == "ydotool"
    assert calls[1][1] == "key"


def test_doctor_returns_structured_report() -> None:
    report = diagnose_ghosty_env(display=DisplayInfo(width=1280, height=720), force_refresh=True)
    assert {"session_type", "desktop", "display", "browsers", "tools"} <= report.keys()
    assert report["display"]["width"] == 1280
    assert isinstance(report["tools"]["tesseract"], bool)
    # Second call returns cached report
    cached = diagnose_ghosty_env(display=DisplayInfo(width=999, height=999))
    assert cached["display"]["width"] == 1280


import asyncio  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402


@pytest.mark.asyncio
async def test_ghosty_stop_cancels_inflight_task(tmp_path: Path) -> None:
    from ghostclaw.agents.memory_agent import MemoryAgent
    from ghostclaw.agents.orchestrator import CentralOrchestrator
    from ghostclaw.llm.mock_provider import MockLLMClient
    from ghostclaw.memory.graph_store import IntentionGraphStore

    store = IntentionGraphStore(tmp_path / "cancel.db")
    await store.initialize()
    try:
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=MemoryAgent(store))
        started = asyncio.Event()

        async def _slow_step(instr: str):
            started.set()
            await asyncio.sleep(5.0)
            raise AssertionError("should have been cancelled")

        orch.ghosty._execute_single_step = _slow_step  # type: ignore[method-assign]
        await orch.ghosty.start(mode="dry_run")
        run_task = asyncio.create_task(orch.ghosty.step("scroll down"))
        await asyncio.wait_for(started.wait(), timeout=2.0)

        stopped = orch.ghosty.stop()
        assert stopped.state == "stopped"
        res = await asyncio.wait_for(run_task, timeout=2.0)
        assert res.ok is False
        assert res.state == "stopped"
        assert "cancelled" in res.summary.lower()
    finally:
        await store.close()
