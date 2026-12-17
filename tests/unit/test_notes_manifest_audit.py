"""Unit tests for NotesManager, CommandManifest, SQLite audit_log, and kill switch."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ghostclaw.agents.execution_agent import ExecutionAgent
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.api.app import create_app
from ghostclaw.config import Settings
from ghostclaw.execution.manifest import CommandManifest, NotesManager
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ActionTier, ApprovalStatus


def test_notes_manager_safety_and_listing(tmp_path: Path) -> None:
    mgr = NotesManager(tmp_path / "Notes" / "GhostClaw")
    note_path = mgr.write_note(title="Architecture Ideas", content="Keep SQLite WAL.")
    assert note_path.is_file()
    assert len(mgr.list_notes()) == 1

    with pytest.raises(PermissionError):
        mgr._safe_note_path(".env")
    with pytest.raises(PermissionError):
        mgr._safe_note_path("../escape.md")


def test_command_manifest_allowlist(tmp_path: Path) -> None:
    manifest_path = tmp_path / "commands.json"
    manifest_path.write_text(
        json.dumps({"hello": {"argv": ["echo", "hi"], "description": "Say hi"}}),
        encoding="utf-8",
    )
    manifest = CommandManifest(manifest_path)
    cmds = manifest.load_commands()
    assert "hello" in cmds
    assert "git_status" in cmds

    res = manifest.run("hello", dry_run=True)
    assert res.ok is True
    assert res.command == ["echo", "hi"]

    with pytest.raises(PermissionError):
        manifest.run("rm_rf", dry_run=True)


async def test_execution_notes_manifest_audit_and_kill_switch(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "audit.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        exec_agent = ExecutionAgent(llm=MockLLMClient(), memory=memory)
        notes_dir = tmp_path / "notes"
        manifest_path = tmp_path / "commands.json"

        # 1. Queue & approve save_note
        q_note = await exec_agent.request_action(
            action_type="save_note",
            summary="Save design note",
            payload={"title": "Design Note", "content": "Epistemic first.", "project_id": "gc"},
            action_tier=ActionTier.USER_CONFIRMED,
        )
        aid = q_note.approval_ids[0]
        await store.resolve_approval(aid, ApprovalStatus.APPROVED)
        res = await exec_agent.execute_approved(aid, notes_dir=notes_dir)
        assert "Saved note" in res.response_text
        assert (notes_dir / "design-note.md").is_file()

        # 2. Queue & approve run_manifest_command
        q_cmd = await exec_agent.request_action(
            action_type="run_manifest_command",
            summary="Check uptime",
            payload={"command_name": "uptime"},
            action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
        )
        cid = q_cmd.approval_ids[0]
        await store.resolve_approval(cid, ApprovalStatus.APPROVED)
        cmd_res = await exec_agent.execute_approved(
            cid, manifest_path=manifest_path, dry_run=True
        )
        assert "[dry-run]" in cmd_res.response_text

        # 3. Audit log recorded both
        logs = await store.list_audit_logs()
        assert len(logs) == 2
        assert {entry["action_type"] for entry in logs} == {"save_note", "run_manifest_command"}

        # 4. Kill switch blocks execution
        exec_agent.automation_paused = True
        with pytest.raises(PermissionError, match="kill switch"):
            await exec_agent.execute_approved(cid, manifest_path=manifest_path, dry_run=True)
    finally:
        await store.close()


async def test_orchestrator_natural_note_taking_and_api(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "nl_note.db")
    await store.initialize()
    try:
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=MemoryAgent(store))
        res = await orch.handle_user_message("take a note: Test GhostCat states next")
        assert res.routed_to == ["execution"]
        assert len(res.approval_ids) == 1
    finally:
        await store.close()

    app = create_app(
        Settings(
            data_dir=tmp_path,
            llm_provider="mock",
            notes_dir=tmp_path / "notes_api",
            commands_manifest_path=tmp_path / "cmds_api.json",
        )
    )
    with TestClient(app) as client:
        assert client.get("/notes").status_code == 200
        assert "git_status" in client.get("/commands").json()
        assert client.get("/audit").status_code == 200
        assert client.post("/automation/pause").json()["automation_paused"] is True
        assert client.post("/automation/resume").json()["automation_paused"] is False
