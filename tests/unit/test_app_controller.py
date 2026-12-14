"""Unit tests for AppController and ExecutionAgent app/media authorization."""

from pathlib import Path

import pytest

from ghostclaw.agents.execution_agent import ExecutionAgent
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.execution.app_controller import AppController
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ActionTier, ApprovalStatus


def test_app_controller_allowlist_and_path_safety(tmp_path: Path) -> None:
    ctrl = AppController()

    # Non-allowlisted app must raise PermissionError
    with pytest.raises(PermissionError):
        ctrl.open_app("rm", dry_run=True)

    res = ctrl.open_app("firefox", dry_run=True)
    assert res.ok is True
    assert "firefox" in res.message

    # https:// URL allowed
    url_res = ctrl.open_target("https://modelcontextprotocol.io", dry_run=True)
    assert url_res.ok is True

    # Local path outside allowed_dirs blocked
    allowed = tmp_path / "projects"
    allowed.mkdir()
    doc = allowed / "notes.md"
    doc.write_text("hi", encoding="utf-8")

    ok_file = ctrl.open_target(str(doc), allowed_dirs=[allowed], dry_run=True)
    assert ok_file.ok is True

    with pytest.raises(PermissionError):
        ctrl.open_target(str(tmp_path / "secret.txt"), allowed_dirs=[allowed], dry_run=True)

    # Media controls
    play_res = ctrl.media_control("play-pause", dry_run=True)
    assert play_res.command[-1] == "play-pause"
    vol_res = ctrl.media_control("volume-up", dry_run=True)
    assert "wpctl" in vol_res.command[0]


async def test_execution_agent_gates_app_and_media_actions(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "app_ctrl.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        exec_agent = ExecutionAgent(llm=MockLLMClient(), memory=memory)

        queued = await exec_agent.request_action(
            action_type="open_app",
            summary="Open Firefox",
            payload={"app_name": "firefox"},
            action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
        )
        appr_id = queued.approval_ids[0]

        with pytest.raises(PermissionError):
            await exec_agent.execute_approved(appr_id, dry_run=True)

        await store.resolve_approval(appr_id, ApprovalStatus.APPROVED)
        done = await exec_agent.execute_approved(appr_id, dry_run=True)
        assert "[dry-run] Would launch firefox" in done.response_text
    finally:
        await store.close()
