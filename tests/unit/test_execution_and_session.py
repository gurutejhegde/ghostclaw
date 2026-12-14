"""Unit tests for ExecutionAgent permission boundaries, WorkSessionAgent, and ProactiveAgent."""

from pathlib import Path

import pytest

from ghostclaw.agents.execution_agent import ExecutionAgent, ensure_within_allowed_dirs
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.proactive_agent import ProactiveIntelligenceAgent
from ghostclaw.agents.work_session_agent import WorkSessionAgent
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ActionTier, ApprovalStatus, EpistemicStatus, NodeType


@pytest.fixture
async def deps(tmp_path: Path):
    store = IntentionGraphStore(tmp_path / "exec_test.db")
    await store.initialize()
    memory = MemoryAgent(store)
    llm = MockLLMClient(responder=lambda p, s: "Recovered: working on GhostClaw MCP.")
    yield memory, llm, tmp_path
    await store.close()


def test_path_containment_blocks_traversal(tmp_path: Path) -> None:
    allowed = [tmp_path / "workspace"]
    allowed[0].mkdir()
    ok = ensure_within_allowed_dirs(allowed[0] / "notes.md", allowed)
    assert ok == (allowed[0] / "notes.md").resolve()

    with pytest.raises(PermissionError):
        ensure_within_allowed_dirs(allowed[0] / ".." / "secret.txt", allowed)


async def test_execution_agent_requires_approval_and_enforces_path_scope(deps) -> None:
    memory, llm, tmp_path = deps
    allowed_dir = tmp_path / "allowed"
    allowed_dir.mkdir()
    exec_agent = ExecutionAgent(llm=llm, memory=memory)

    target_file = allowed_dir / "summary.md"
    queued = await exec_agent.request_action(
        action_type="write_project_note",
        summary="Write project summary note",
        payload={"path": str(target_file), "content": "# GhostClaw Notes", "project_id": "gc"},
        action_tier=ActionTier.USER_CONFIRMED,
    )
    assert len(queued.approval_ids) == 1
    approval_id = queued.approval_ids[0]

    # Must NOT execute while still pending
    with pytest.raises(PermissionError):
        await exec_agent.execute_approved(approval_id, allowed_dirs=[allowed_dir])
    assert not target_file.exists()

    # Approve and execute
    await memory.store.resolve_approval(approval_id, ApprovalStatus.APPROVED)
    done = await exec_agent.execute_approved(approval_id, allowed_dirs=[allowed_dir])
    assert done.epistemic_status == EpistemicStatus.CONFIRMED
    assert target_file.read_text(encoding="utf-8") == "# GhostClaw Notes"

    # Path outside allowed_dirs must still be rejected even if approved
    bad_queued = await exec_agent.request_action(
        action_type="write_project_note",
        summary="Write outside allowed",
        payload={"path": str(tmp_path / "outside.md"), "content": "nope"},
        action_tier=ActionTier.USER_CONFIRMED,
    )
    bad_id = bad_queued.approval_ids[0]
    await memory.store.resolve_approval(bad_id, ApprovalStatus.APPROVED)
    with pytest.raises(PermissionError):
        await exec_agent.execute_approved(bad_id, allowed_dirs=[allowed_dir])


async def test_work_session_and_proactive_agents(deps) -> None:
    memory, llm, _ = deps
    ws = WorkSessionAgent(llm=llm, memory=memory)
    proactive = ProactiveIntelligenceAgent(llm=llm, memory=memory)

    await ws.record_checkpoint(
        project_id="gc",
        active_intention="Build MCP Server",
        open_tasks=["Add stdio transport"],
        next_actions=["Test with Claude Code"],
    )
    rec = await ws.summarize_for_recovery(project_id="gc")
    assert "GhostClaw MCP" in rec.response_text

    await memory.record_observation(
        node_type=NodeType.RESOURCE,
        title="mcp_notes.txt",
        project_id="gc",
    )
    nudge = await proactive.evaluate(project_id="gc")
    assert nudge.metadata["nudge_count"] >= 1
    assert len(nudge.clarification_questions) >= 1
