"""Unit tests for epistemic invariants, SQLite Intention Graph, and working memory."""

import asyncio
from pathlib import Path

import pytest

from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.memory.working_memory import WorkingMemoryStore
from ghostclaw.models.epistemic import (
    ActionTier,
    ApprovalItem,
    ApprovalStatus,
    EdgeType,
    EpistemicStatus,
    EpistemicViolationError,
    GraphEdge,
    GraphNode,
    LifecycleState,
    NodeType,
    Provenance,
    WorkSessionCheckpoint,
)


@pytest.fixture
async def store(tmp_path: Path) -> IntentionGraphStore:
    db_path = tmp_path / "test_ghostclaw.db"
    graph_store = IntentionGraphStore(db_path)
    await graph_store.initialize()
    yield graph_store
    await graph_store.close()


async def test_sqlite_pragmas_and_idempotent_init(store: IntentionGraphStore) -> None:
    async with store.conn.execute("PRAGMA journal_mode;") as cur:
        mode = (await cur.fetchone())[0]
    async with store.conn.execute("PRAGMA foreign_keys;") as cur:
        fk = (await cur.fetchone())[0]
    assert mode.lower() == "wal"
    assert fk == 1

    # Re-running initialize must be idempotent
    await store.initialize()


async def test_epistemic_invariant_blocks_silent_confirmation(
    store: IntentionGraphStore,
) -> None:
    prov = Provenance(source_type="agent", source_id="intent_discovery")
    bad_node = GraphNode(
        node_type=NodeType.INTENTION,
        title="Learn Rust",
        epistemic_status=EpistemicStatus.CONFIRMED,
        provenance=prov,
    )
    with pytest.raises(EpistemicViolationError):
        await store.create_node(bad_node, user_confirmed=False)

    hyp_node = GraphNode(
        node_type=NodeType.INTENTION,
        title="Learn Rust",
        epistemic_status=EpistemicStatus.HYPOTHESIS,
        provenance=prov,
    )
    created = await store.create_node(hyp_node)
    assert created.epistemic_status == EpistemicStatus.HYPOTHESIS

    # Silent promotion on update must also fail
    with pytest.raises(EpistemicViolationError):
        await store.update_node(created.id, epistemic_status=EpistemicStatus.CONFIRMED)

    # Explicit confirmation succeeds
    confirmed = await store.confirm_node(created.id)
    assert confirmed.epistemic_status == EpistemicStatus.CONFIRMED
    assert confirmed.confidence == 1.0


async def test_fts5_search_and_project_scoping(store: IntentionGraphStore) -> None:
    prov = Provenance(source_type="user", source_id="user")
    await store.create_node(
        GraphNode(
            node_type=NodeType.DECISION,
            title="Use SQLite WAL for GhostClaw",
            content="Embedded SQLite with FTS5 avoids paid vector DBs.",
            project_id="proj_ghostclaw",
            epistemic_status=EpistemicStatus.CONFIRMED,
            provenance=prov,
        ),
        user_confirmed=True,
    )
    await store.create_node(
        GraphNode(
            node_type=NodeType.KNOWLEDGE,
            title="SQLite recipe notes",
            content="Personal cooking notes unrelated to GhostClaw.",
            project_id="proj_personal",
            epistemic_status=EpistemicStatus.CONFIRMED,
            provenance=prov,
        ),
        user_confirmed=True,
    )

    scoped = await store.search("SQLite", project_id="proj_ghostclaw")
    assert len(scoped) == 1
    assert scoped[0].project_id == "proj_ghostclaw"

    # Special punctuation in search must not crash FTS5
    safe = await store.search("SQLite: (WAL) - FTS5!")
    assert len(safe) == 1


async def test_graph_edges_and_multihop_traversal(store: IntentionGraphStore) -> None:
    prov = Provenance(source_type="user", source_id="user")
    n1 = await store.create_node(
        GraphNode(
            node_type=NodeType.PROJECT,
            title="GhostClaw",
            project_id="proj_gc",
            epistemic_status=EpistemicStatus.CONFIRMED,
            provenance=prov,
        ),
        user_confirmed=True,
    )
    n2 = await store.create_node(
        GraphNode(
            node_type=NodeType.DECISION,
            title="MCP Gateway",
            project_id="proj_gc",
            epistemic_status=EpistemicStatus.CONFIRMED,
            provenance=prov,
        ),
        user_confirmed=True,
    )
    n3 = await store.create_node(
        GraphNode(
            node_type=NodeType.RESOURCE,
            title="mcp_spec.md",
            project_id="proj_gc",
            epistemic_status=EpistemicStatus.OBSERVED,
            provenance=Provenance(source_type="observation", source_id="file_adapter"),
        )
    )

    await store.create_edge(
        GraphEdge(
            source_node_id=n2.id,
            target_node_id=n1.id,
            edge_type=EdgeType.PART_OF,
            epistemic_status=EpistemicStatus.CONFIRMED,
            provenance=prov,
        ),
        user_confirmed=True,
    )
    await store.create_edge(
        GraphEdge(
            source_node_id=n3.id,
            target_node_id=n2.id,
            edge_type=EdgeType.SUPPORTS,
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            provenance=Provenance(source_type="agent", source_id="file_agent"),
        )
    )

    hop1_nodes, _ = await store.get_neighbors(n1.id, hops=1)
    assert {n.id for n in hop1_nodes} == {n2.id}

    hop2_nodes, hop2_edges = await store.get_neighbors(n1.id, hops=2)
    assert {n.id for n in hop2_nodes} == {n2.id, n3.id}
    assert len(hop2_edges) == 2


async def test_work_session_and_approval_lifecycle(store: IntentionGraphStore) -> None:
    session = WorkSessionCheckpoint(
        project_id="proj_gc",
        active_intention="Implement Intention Graph",
        open_files=["backend/ghostclaw/memory/graph_store.py"],
        open_tasks=["Add unit tests"],
        last_decision="Use SQLite FTS5",
        next_actions=["Run pytest"],
        summary="Memory layer implemented; tests pending.",
    )
    await store.save_work_session(session)
    latest = await store.get_latest_work_session("proj_gc")
    assert latest is not None
    assert latest.active_intention == "Implement Intention Graph"
    assert latest.next_actions == ["Run pytest"]

    approval = await store.create_approval(
        ApprovalItem(
            action_tier=ActionTier.USER_CONFIRMED,
            target_type="node",
            target_id="node_123",
            proposed_by="mcp:claude_code",
            summary="Confirm architectural decision: Use FastMCP",
            payload={"lifecycle_state": LifecycleState.ACTIVE.value},
        )
    )
    pending = await store.list_approvals(ApprovalStatus.PENDING)
    assert len(pending) == 1
    assert pending[0].id == approval.id

    resolved = await store.resolve_approval(approval.id, ApprovalStatus.APPROVED)
    assert resolved.status == ApprovalStatus.APPROVED
    assert resolved.resolved_at is not None


async def test_concurrent_async_writes(store: IntentionGraphStore) -> None:
    prov = Provenance(source_type="observation", source_id="sim")

    async def write_one(idx: int) -> None:
        await store.create_node(
            GraphNode(
                node_type=NodeType.ACTIVITY,
                title=f"Event {idx}",
                project_id="proj_conc",
                epistemic_status=EpistemicStatus.OBSERVED,
                provenance=prov,
            )
        )

    await asyncio.gather(*(write_one(i) for i in range(20)))
    nodes = await store.list_nodes(project_id="proj_conc", limit=50)
    assert len(nodes) == 20


def test_working_memory_isolation_and_ttl() -> None:
    wm = WorkingMemoryStore()
    wm.put("browser_agent", "session_topic", "MCP protocol")
    wm.put("file_agent", "session_topic", "Downloads cleanup")

    assert wm.get("browser_agent", "session_topic") == "MCP protocol"
    assert wm.get("file_agent", "session_topic") == "Downloads cleanup"

    wm.put("browser_agent", "expired_key", "temp", ttl_seconds=-1.0)
    assert wm.get("browser_agent", "expired_key") is None
    assert "expired_key" not in wm.snapshot("browser_agent")

    wm.clear("browser_agent")
    assert wm.snapshot("browser_agent") == {}
