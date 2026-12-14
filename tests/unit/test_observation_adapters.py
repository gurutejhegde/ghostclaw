"""Unit tests for Simulated, File, Browser, and App observation adapters."""

import sqlite3
import subprocess
from pathlib import Path

import pytest

from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus
from ghostclaw.observation.app_adapter import AppObservationAdapter
from ghostclaw.observation.base import ObservationEvent, PermissionManager
from ghostclaw.observation.browser_adapter import BrowserObservationAdapter
from ghostclaw.observation.file_adapter import FileObservationAdapter
from ghostclaw.observation.simulated import SimulatedObservationAdapter


@pytest.fixture
async def permissions(tmp_path: Path) -> PermissionManager:
    store = IntentionGraphStore(tmp_path / "obs_perms.db")
    await store.initialize()
    pm = PermissionManager(store)
    yield pm
    await store.close()


async def test_simulated_observation_adapter() -> None:
    sim = SimulatedObservationAdapter(scenario="tutorial_download")
    events = await sim.collect(project_id="proj_gc")
    assert len(events) == 1
    assert events[0].epistemic_status == EpistemicStatus.OBSERVED
    assert events[0].project_id == "proj_gc"

    custom = ObservationEvent(
        adapter="simulated",
        title="Custom event",
        summary="Manual fixture",
        evidence_ref="sim://custom",
    )
    sim.push_event(custom)
    out = await sim.collect()
    assert len(out) == 1
    assert out[0].title == "Custom event"


async def test_file_adapter_permission_boundaries(
    permissions: PermissionManager, tmp_path: Path
) -> None:
    allowed_dir = tmp_path / "downloads"
    allowed_dir.mkdir()
    (allowed_dir / "guide.md").write_text("# MCP Guide", encoding="utf-8")
    secret_dir = tmp_path / "secrets"
    secret_dir.mkdir()
    (secret_dir / "keys.txt").write_text("secret", encoding="utf-8")

    adapter = FileObservationAdapter(permissions)

    # Blocked before grant
    with pytest.raises(PermissionError):
        await adapter.scan_directory(allowed_dir)

    await permissions.grant(scope_type="watch_dir", scope_value=str(allowed_dir))
    events = await adapter.collect(project_id="proj_gc")
    assert len(events) == 1
    assert events[0].title == "guide.md"

    # Unrelated directory and traversal still blocked
    with pytest.raises(PermissionError):
        await adapter.scan_directory(secret_dir)
    with pytest.raises(PermissionError):
        await adapter.scan_directory(allowed_dir / ".." / "secrets")

    await permissions.revoke(scope_type="watch_dir", scope_value=str(allowed_dir))
    assert await adapter.collect() == []


async def test_browser_adapter_readonly_snapshot(
    permissions: PermissionManager, tmp_path: Path
) -> None:
    history_db = tmp_path / "History"
    conn = sqlite3.connect(history_db)
    conn.execute(
        "CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER)"
    )
    conn.execute(
        "INSERT INTO urls VALUES (?, ?, ?, ?)",
        ("https://modelcontextprotocol.io", "MCP Docs", 4, 1000),
    )
    conn.commit()
    conn.close()

    adapter = BrowserObservationAdapter(permissions)
    with pytest.raises(PermissionError):
        await adapter.read_history_snapshot(history_db)

    await permissions.grant(scope_type="browser_profile", scope_value=str(history_db))
    events = await adapter.collect(project_id="proj_gc")
    assert len(events) == 1
    assert events[0].title == "MCP Docs"
    assert events[0].metadata["url"] == "https://modelcontextprotocol.io"


async def test_app_adapter_git_workspace(
    permissions: PermissionManager, tmp_path: Path
) -> None:
    repo = tmp_path / "my_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")

    adapter = AppObservationAdapter(permissions)
    with pytest.raises(PermissionError):
        await adapter.inspect_workspace(repo)

    await permissions.grant(scope_type="app_workspace", scope_value=str(repo))
    events = await adapter.collect(project_id="proj_gc")
    assert len(events) == 1
    assert "main" in events[0].title
    assert events[0].metadata["dirty_count"] == 1
