"""Tests for Platform Abstraction, Directory Intelligence, Notes PKM,
Routines/Reminders, Recovery Ledger, and Enhanced API Routes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.api.app import create_app
from ghostclaw.config import Settings
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import NodeType
from ghostclaw.notes_service import NotesKnowledgeService
from ghostclaw.observation.directory_intelligence import DirectoryIntelligenceService
from ghostclaw.platform.base import WindowInfo
from ghostclaw.platform.linux import LinuxPlatformController
from ghostclaw.platform.windows import WindowsPlatformController
from ghostclaw.recovery.service import RecoveryService
from ghostclaw.routines.service import RoutineService


def test_windows_controller_with_mocked_win32() -> None:
    calls: list[tuple[str, object]] = []

    class _FakeUser32:
        def list_windows_mock(self) -> list[WindowInfo]:
            return [
                WindowInfo(
                    window_id="101",
                    title="GhostClaw - Visual Studio Code",
                    app_name="Code.exe",
                    pid=42,
                    x=10,
                    y=20,
                    width=1000,
                    height=700,
                    is_active=True,
                )
            ]

        def ShowWindow(self, hwnd: int, cmd: int) -> bool:
            calls.append(("ShowWindow", (hwnd, cmd)))
            return True

        def SetForegroundWindow(self, hwnd: int) -> bool:
            calls.append(("SetForegroundWindow", hwnd))
            return True

        def PostMessageW(self, hwnd: int, msg: int, w: int, l_param: int) -> bool:
            calls.append(("PostMessageW", (hwnd, msg)))
            return True

        def MoveWindow(self, hwnd: int, x: int, y: int, w: int, h: int, repaint: bool) -> bool:
            calls.append(("MoveWindow", (hwnd, x, y, w, h)))
            return True

    ctrl = WindowsPlatformController(user32=_FakeUser32())
    caps = ctrl.detect_capabilities()
    assert caps.os_name == "windows"
    assert caps.window_list is True
    assert caps.window_control is True

    wins = ctrl.list_windows()
    assert len(wins) == 1 and wins[0].is_active

    assert ctrl.focus_window("Visual Studio Code").ok is True
    assert ctrl.minimize_window("101").ok is True
    assert ctrl.maximize_window("101").ok is True
    assert ctrl.restore_window("101").ok is True
    assert ctrl.resize_move_window("101", x=0, y=0, width=800, height=600).ok is True
    assert ctrl.close_window("101").ok is True
    assert ctrl.close_app("unknown_system_daemon").ok is False
    assert any(c[0] == "MoveWindow" for c in calls)
    assert any(c[0] == "PostMessageW" for c in calls)


def test_linux_controller_capabilities_and_safe_close_guard() -> None:
    ctrl = LinuxPlatformController()
    caps = ctrl.detect_capabilities()
    assert caps.os_name == "linux"
    assert caps.process_inspect is True
    assert ctrl.close_app("not_in_allowlist_xyz").ok is False


@pytest.mark.asyncio
async def test_directory_intelligence_scan_dedupe_relations_and_safety(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    proj = root / "ghostclaw_demo"
    proj.mkdir(parents=True)
    (proj / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (proj / "orchestrator.py").write_text("class Orchestrator: pass\n", encoding="utf-8")
    (proj / "orchestrator_docs.md").write_text("# Orchestrator docs\n", encoding="utf-8")
    (proj / "python_tutorial.md").write_text("# Python tutorial guide\n", encoding="utf-8")
    (proj / "report_v1.txt").write_text("draft content", encoding="utf-8")
    (proj / "report_v2.txt").write_text("updated content", encoding="utf-8")
    (proj / "dup_a.txt").write_text("identical bytes 123456", encoding="utf-8")
    (proj / "dup_b.txt").write_text("identical bytes 123456", encoding="utf-8")
    (proj / ".env").write_text("SECRET_KEY=never_read_me", encoding="utf-8")
    ignored = proj / "node_modules"
    ignored.mkdir()
    (ignored / "skip.js").write_text("ignored", encoding="utf-8")

    # Symlink escaping outside root must be skipped safely
    outside = tmp_path / "outside.txt"
    outside.write_text("outside secret", encoding="utf-8")
    (proj / "escape.txt").symlink_to(outside)

    store = IntentionGraphStore(tmp_path / "dir.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        svc = DirectoryIntelligenceService(memory=mem)
        report = await svc.scan(root, project_id="proj_demo", ingest_to_graph=True)

        assert report.status == "completed"
        assert report.skipped_sensitive >= 1
        assert report.skipped_symlinks == 1
        assert all("node_modules" not in f.rel_path for f in report.files)
        env_rec = next(f for f in report.files if f.name == ".env")
        assert env_rec.sensitive is True and env_rec.snippet == ""

        assert len(report.duplicate_groups) == 1
        rels = {r.relation for r in report.relationships}
        assert "duplicate_of" in rels
        assert "docs_for" in rels
        assert "version_of" in rels
        assert "ghostclaw_demo" in report.detected_projects

        # Re-scan deduplicates graph nodes instead of doubling count
        n_first = len(await store.list_nodes(node_type=NodeType.RESOURCE))
        await svc.scan(root, project_id="proj_demo", ingest_to_graph=True)
        n_second = len(await store.list_nodes(node_type=NodeType.RESOURCE))
        assert n_first == n_second

        # Natural Q&A answers from real report
        assert "duplicate" in svc.answer_question(report, "Are there duplicate documents?").lower()
        assert (
            "tutorial"
            in svc.answer_question(report, "Where should this tutorial belong?").lower()
        )

        history = await svc.list_scan_history()
        assert len(history) == 2
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_notes_pkm_tags_backlinks_actions_and_daily(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "notes.db")
    await store.initialize()
    try:
        svc = NotesKnowledgeService(notes_dir=tmp_path / "notes", store=store)
        await svc.create_or_update_note(
            title="Architecture Plan",
            content="Core design uses SQLite WAL and FTS5.\n- [ ] Write migration tests",
            category="project",
            tags=["arch", "sqlite"],
            project_id="proj_a",
            pinned=True,
        )
        await svc.create_or_update_note(
            title="Sprint Log",
            content="Reviewed [[Architecture Plan]] for SQLite WAL performance.",
            category="meeting",
            tags=["sprint"],
            project_id="proj_a",
        )
        daily = await svc.get_or_create_daily_note(project_id="proj_a")
        assert daily["category"] == "daily"

        detail = await svc.get_note_detail("architecture-plan.md")
        assert "Write migration tests" in detail["action_items"]
        assert "sprint-log.md" in detail["backlinks"]
        assert any(r["name"] == "sprint-log.md" for r in detail["related"])

        filtered = await svc.list_notes(tag="sqlite")
        assert len(filtered) == 1 and filtered[0]["pinned"] is True
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_routines_reminders_and_daily_overview(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "rtn.db")
    await store.initialize()
    try:
        svc = RoutineService(store=store)
        rtn = await svc.create_routine(
            name="Morning Review",
            category="morning",
            tasks=["Check priorities", "Review notes"],
            recurrence="daily",
        )
        assert (await svc.set_paused(rtn["id"], True)) is True
        assert (await svc.set_paused(rtn["id"], False)) is True
        await svc.complete_routine(rtn["id"], completed_tasks=["Check priorities"])

        past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        await svc.create_reminder(title="Standup", due_at=past, recurrence="daily")
        fired_1 = await svc.check_and_fire_due_reminders()
        fired_2 = await svc.check_and_fire_due_reminders()
        assert len(fired_1) == 1
        assert len(fired_2) == 0  # deduplicated & advanced to tomorrow!

        ov = await svc.daily_overview()
        assert len(ov["routines"]) == 1
        assert ov["routines"][0]["completed_today"] is True
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_recovery_ledger_idempotency_and_bounded_retries(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "rec.db")
    await store.initialize()
    try:
        svc = RecoveryService(store=store)
        safe_run = await svc.start_run(
            workflow_type="browser",
            title="Search docs",
            pending_steps=["open_tab", "navigate"],
            is_idempotent=True,
            max_retries=1,
        )
        await svc.record_step_complete(safe_run["id"], "open_tab")
        failed = await svc.fail_run(safe_run["id"], reason="timeout")
        assert failed["last_completed_step"] == "open_tab"

        resumed = await svc.request_resume(safe_run["id"])
        assert resumed["retry_count"] == 1 and resumed["status"] == "running"

        await svc.fail_run(safe_run["id"], reason="timeout again")
        with pytest.raises(RuntimeError, match="Retry limit reached"):
            await svc.request_resume(safe_run["id"])

        unsafe = await svc.start_run(
            workflow_type="email",
            title="Send invoice",
            is_idempotent=False,
        )
        await svc.fail_run(unsafe["id"], reason="network drop")
        with pytest.raises(PermissionError, match="non-idempotent"):
            await svc.request_resume(unsafe["id"])
        assert await svc.dismiss_run(unsafe["id"]) is True
    finally:
        await store.close()


def test_enhanced_api_endpoints_end_to_end(tmp_path: Path) -> None:
    scan_dir = tmp_path / "files"
    scan_dir.mkdir()
    (scan_dir / "notes.md").write_text("# GhostClaw notes\n", encoding="utf-8")

    settings = Settings(
        data_dir=tmp_path,
        db_filename="api.db",
        notes_dir=tmp_path / "gc_notes",
        llm_provider="mock",
        observation_mode="simulated",
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/platform/capabilities").status_code == 200
        assert client.get("/platform/windows").status_code == 200
        close_resp = client.post(
            "/platform/window-action",
            json={"action": "close", "target": "anything", "confirmed": False},
        )
        assert close_resp.status_code == 409

        scan_resp = client.post("/directories/scan", json={"path": str(scan_dir)})
        assert scan_resp.status_code == 200
        assert scan_resp.json()["file_count"] == 1
        assert len(client.get("/directories/scans").json()) == 1

        arch = client.get("/architecture/graph").json()
        assert any(a["id"] == "orchestrator" for a in arch["agents"])
        assert len(arch["links"]) >= 10

        n_resp = client.post(
            "/notes",
            json={
                "title": "Test PKM",
                "content": "Hello [[Other]]\n- [ ] Do thing",
                "tags": ["t1"],
            },
        )
        assert n_resp.status_code == 200
        assert n_resp.json()["action_items"] == ["Do thing"]
        assert client.post("/notes/daily").status_code == 200

        r_resp = client.post(
            "/routines",
            json={"name": "Study Block", "category": "study", "tasks": ["Read docs"]},
        )
        assert r_resp.status_code == 200
        assert client.get("/daily-overview").status_code == 200
        assert client.get("/recovery/runs").status_code == 200
        assert client.get("/ppi/feedback").status_code == 200
        assert isinstance(SimpleNamespace, type)
