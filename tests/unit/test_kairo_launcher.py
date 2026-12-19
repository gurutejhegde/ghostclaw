"""Unit tests for KairoProcessManager auto-start and clean shutdown."""

from pathlib import Path

from ghostclaw.voice.kairo_bridge import KairoProcessManager, KairoVoiceBridge


class _FakeProc:
    def __init__(self) -> None:
        self.terminated = False
        self.waited = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        return 0

    def kill(self) -> None:
        self.terminated = True


async def test_kairo_process_manager_disabled_or_already_running(tmp_path: Path) -> None:
    spawned: list[list[str]] = []

    def fake_popen(cmd, **kwargs):
        spawned.append(cmd)
        return _FakeProc()

    # Disabled -> does nothing
    disabled_mgr = KairoProcessManager(
        bridge=KairoVoiceBridge(enabled=False),
        kairo_dir=tmp_path,
        popen_fn=fake_popen,  # type: ignore[arg-type]
    )
    assert await disabled_mgr.ensure_running() is False
    assert spawned == []

    # Enabled + healthy -> does not spawn duplicate
    healthy_bridge = KairoVoiceBridge(enabled=True)

    async def always_healthy() -> bool:
        return True

    healthy_bridge.health_check = always_healthy  # type: ignore[method-assign]
    healthy_mgr = KairoProcessManager(
        bridge=healthy_bridge,
        kairo_dir=tmp_path,
        popen_fn=fake_popen,  # type: ignore[arg-type]
    )
    assert await healthy_mgr.ensure_running() is True
    assert spawned == []


async def test_kairo_process_manager_spawns_and_stops_cleanly(tmp_path: Path) -> None:
    kairo_dir = tmp_path / "voice"
    kairo_dir.mkdir()
    fake_proc = _FakeProc()
    spawned_cmds: list[list[str]] = []
    checks = 0

    def fake_popen(cmd, **kwargs):
        spawned_cmds.append(cmd)
        return fake_proc

    bridge = KairoVoiceBridge(enabled=True)

    async def becomes_healthy() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 2

    bridge.health_check = becomes_healthy  # type: ignore[method-assign]
    mgr = KairoProcessManager(
        bridge=bridge,
        kairo_dir=kairo_dir,
        autostart=True,
        popen_fn=fake_popen,  # type: ignore[arg-type]
    )
    ok = await mgr.ensure_running(wait_seconds=3.0)
    assert ok is True
    assert len(spawned_cmds) == 1
    assert spawned_cmds[0][-3:] == ["run", "kairo", "serve"]

    mgr.stop()
    assert fake_proc.terminated is True
    assert fake_proc.waited is True
