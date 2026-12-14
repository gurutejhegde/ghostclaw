"""Unit tests for MemoryAgent epistemic gating, approval workflow, and scoped retrieval."""

from pathlib import Path

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import (
    ApprovalStatus,
    EdgeType,
    EpistemicStatus,
    NodeType,
    WorkSessionCheckpoint,
)


@pytest.fixture
async def memory_agent(tmp_path: Path) -> MemoryAgent:
    store = IntentionGraphStore(tmp_path / "memory_agent.db")
    await store.initialize()
    agent = MemoryAgent(store)
    yield agent
    await store.close()


async def test_memory_agent_epistemic_partitioning_and_project_scoping(
    memory_agent: MemoryAgent,
) -> None:
    proj = await memory_agent.record_user_fact(
        node_type=NodeType.PROJECT,
        title="GhostClaw",
        project_id="proj_gc",
    )
    obs = await memory_agent.record_observation(
        node_type=NodeType.RESOURCE,
        title="Downloaded mcp_guide.pdf",
        project_id="proj_gc",
        source_id="file_adapter",
    )
    hyp = await memory_agent.record_hypothesis(
        node_type=NodeType.INTENTION,
        title="Guide may relate to GhostClaw MCP server",
        project_id="proj_gc",
    )
    unk = await memory_agent.record_hypothesis(
        node_type=NodeType.INTENTION,
        title="Whether user wants stdio or SSE first",
        project_id="proj_gc",
        is_unknown=True,
    )
    # Unrelated personal project must not leak into proj_gc bundle
    await memory_agent.record_user_fact(
        node_type=NodeType.INTENTION,
        title="Learn sourdough baking",
        project_id="proj_personal",
    )

    edge = await memory_agent.link_nodes(
        source_node_id=obs.id,
        target_node_id=proj.id,
        edge_type=EdgeType.RELATES_TO,
        rationale="Filename mentions MCP",
    )
    assert edge.epistemic_status == EpistemicStatus.HYPOTHESIS

    bundle = await memory_agent.get_project_context(project_id="proj_gc")
    assert [n.id for n in bundle.confirmed] == [proj.id]
    assert [n.id for n in bundle.observed] == [obs.id]
    assert [n.id for n in bundle.hypotheses] == [hyp.id]
    assert [n.id for n in bundle.unknowns] == [unk.id]


async def test_memory_agent_approval_and_apply_flow(memory_agent: MemoryAgent) -> None:
    proposal = await memory_agent.propose_consequential_update(
        proposed_by="mcp:claude_code",
        summary="Adopt FastMCP for GhostClaw MCP server",
        target_type="create_decision",
        payload={
            "title": "Adopt FastMCP",
            "rationale": "Official Python MCP SDK with stdio & HTTP support",
            "project_id": "proj_gc",
        },
    )
    # Not confirmed yet before approval
    before = await memory_agent.get_project_context(project_id="proj_gc")
    assert before.confirmed == []

    resolved = await memory_agent.approve_and_apply(proposal.id)
    assert resolved.status == ApprovalStatus.APPROVED

    after = await memory_agent.get_project_context(project_id="proj_gc")
    assert len(after.confirmed) == 1
    assert after.confirmed[0].title == "Adopt FastMCP"


async def test_memory_agent_checkpoint_recovery(memory_agent: MemoryAgent) -> None:
    await memory_agent.save_checkpoint(
        WorkSessionCheckpoint(
            project_id="proj_gc",
            active_intention="Build MemoryAgent",
            open_tasks=["Write tests"],
            next_actions=["Run pytest"],
        )
    )
    recovered = await memory_agent.recover_context("proj_gc")
    assert recovered is not None
    assert recovered.active_intention == "Build MemoryAgent"
