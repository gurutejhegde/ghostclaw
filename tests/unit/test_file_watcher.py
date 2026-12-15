"""Unit tests for the zero-token WatchdogManager file watcher."""

import asyncio
from pathlib import Path

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.watcher import WatchdogManager


async def test_watchdog_manager_watches_granted_dir_and_ingests(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "watcher.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        perms = PermissionManager(store)
        watcher = WatchdogManager(permissions=perms, memory=memory, project_id="proj_watch")

        # No grants -> nothing watched
        assert await watcher.start() == 0
        assert watcher.is_running is False

        watch_dir = tmp_path / "watched_downloads"
        watch_dir.mkdir()
        await perms.grant(scope_type="watch_dir", scope_value=str(watch_dir))

        count = await watcher.start()
        assert count == 1
        assert watcher.is_running is True

        # Create a new markdown file and wait briefly for watchdog event
        new_file = watch_dir / "langgraph_notes.md"
        new_file.write_text("# LangGraph Notes\n\nStateful cyclic workflows.", encoding="utf-8")

        for _ in range(25):
            bundle = await memory.get_project_context(project_id="proj_watch")
            if bundle.observed:
                break
            await asyncio.sleep(0.1)

        bundle = await memory.get_project_context(project_id="proj_watch")
        assert len(bundle.observed) >= 1
        assert bundle.observed[0].title == "langgraph_notes.md"
        assert any("LangGraph Notes" in h.title for h in bundle.hypotheses)

        watcher.stop()
        assert watcher.is_running is False
    finally:
        await store.close()
