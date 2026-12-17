"""MemoryAgent — authoritative gatekeeper for GhostClaw's Hybrid Memory."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.memory.working_memory import WorkingMemoryStore
from ghostclaw.models.epistemic import (
    ActionTier,
    ApprovalItem,
    ApprovalStatus,
    EdgeType,
    EpistemicStatus,
    GraphEdge,
    GraphNode,
    LifecycleState,
    NodeType,
    Provenance,
    WorkSessionCheckpoint,
)


class ProjectContextBundle(BaseModel):
    """Scoped context returned to agents or MCP clients for a specific project."""

    project_id: str | None = None
    confirmed: list[GraphNode] = Field(default_factory=list)
    observed: list[GraphNode] = Field(default_factory=list)
    agent_reported: list[GraphNode] = Field(default_factory=list)
    hypotheses: list[GraphNode] = Field(default_factory=list)
    unknowns: list[GraphNode] = Field(default_factory=list)
    latest_session: WorkSessionCheckpoint | None = None


class MemoryAgent:
    """Controls all persistent reads/writes to the Intention Graph and manages working memory."""

    def __init__(
        self,
        store: IntentionGraphStore,
        working_memory: WorkingMemoryStore | None = None,
    ) -> None:
        self.store = store
        self.working = working_memory or WorkingMemoryStore()

    async def record_user_fact(
        self,
        *,
        node_type: NodeType,
        title: str,
        content: str = "",
        project_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        source_id: str = "user",
    ) -> GraphNode:
        """Record an explicitly user-confirmed fact, intention, or decision."""
        node = GraphNode(
            node_type=node_type,
            title=title,
            content=content,
            project_id=project_id,
            epistemic_status=EpistemicStatus.CONFIRMED,
            lifecycle_state=LifecycleState.ACTIVE,
            confidence=1.0,
            metadata=metadata or {},
            provenance=Provenance(source_type="user", source_id=source_id),
        )
        return await self.store.create_node(node, user_confirmed=True)

    async def record_observation(
        self,
        *,
        node_type: NodeType,
        title: str,
        content: str = "",
        project_id: str | None = None,
        source_type: str = "observation",
        source_id: str = "observer",
        epistemic_status: EpistemicStatus = EpistemicStatus.OBSERVED,
        metadata: dict[str, Any] | None = None,
    ) -> GraphNode:
        """Record direct observation or MCP agent-reported evidence (never confirmed)."""
        if epistemic_status == EpistemicStatus.CONFIRMED:
            epistemic_status = EpistemicStatus.OBSERVED

        node = GraphNode(
            node_type=node_type,
            title=title,
            content=content,
            project_id=project_id,
            epistemic_status=epistemic_status,
            lifecycle_state=LifecycleState.ACTIVE,
            confidence=0.85,
            metadata=metadata or {},
            provenance=Provenance(source_type=source_type, source_id=source_id),
        )
        return await self.store.create_node(node, user_confirmed=False)

    async def record_hypothesis(
        self,
        *,
        node_type: NodeType,
        title: str,
        content: str = "",
        project_id: str | None = None,
        source_id: str = "reasoning_partner",
        confidence: float = 0.5,
        is_unknown: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> GraphNode:
        """Record an unconfirmed AI hypothesis or explicit knowledge gap."""
        status = EpistemicStatus.UNKNOWN if is_unknown else EpistemicStatus.HYPOTHESIS
        node = GraphNode(
            node_type=node_type,
            title=title,
            content=content,
            project_id=project_id,
            epistemic_status=status,
            lifecycle_state=LifecycleState.UNCERTAIN,
            confidence=confidence,
            metadata=metadata or {},
            provenance=Provenance(source_type="agent", source_id=source_id),
        )
        return await self.store.create_node(node, user_confirmed=False)

    async def link_nodes(
        self,
        *,
        source_node_id: str,
        target_node_id: str,
        edge_type: EdgeType,
        rationale: str = "",
        source_type: str = "agent",
        source_id: str = "memory_agent",
        epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS,
        user_confirmed: bool = False,
    ) -> GraphEdge:
        """Create a typed relationship with provenance."""
        edge = GraphEdge(
            source_node_id=source_node_id,
            target_node_id=target_node_id,
            edge_type=edge_type,
            epistemic_status=epistemic_status,
            confidence=1.0 if user_confirmed else 0.6,
            rationale=rationale,
            provenance=Provenance(source_type=source_type, source_id=source_id),
        )
        return await self.store.create_edge(edge, user_confirmed=user_confirmed)

    async def propose_consequential_update(
        self,
        *,
        proposed_by: str,
        summary: str,
        target_type: str,
        target_id: str | None = None,
        payload: dict[str, Any] | None = None,
        action_tier: ActionTier = ActionTier.USER_CONFIRMED,
    ) -> ApprovalItem:
        """Queue a consequential memory update or action for explicit user approval."""
        item = ApprovalItem(
            action_tier=action_tier,
            target_type=target_type,
            target_id=target_id,
            proposed_by=proposed_by,
            summary=summary,
            payload=payload or {},
        )
        return await self.store.create_approval(item)

    async def approve_and_apply(self, approval_id: str) -> ApprovalItem:
        """Approve a queued item and apply any supported memory mutation."""
        resolved = await self.store.resolve_approval(approval_id, ApprovalStatus.APPROVED)
        payload = resolved.payload

        if resolved.target_type == "node" and resolved.target_id:
            await self.store.confirm_node(resolved.target_id)
        elif resolved.target_type == "adjust_goal" and resolved.target_id:
            raw_lifecycle = payload.get("lifecycle_state")
            lifecycle = LifecycleState(raw_lifecycle) if raw_lifecycle else None
            await self.store.update_node(
                resolved.target_id,
                title=payload.get("title"),
                lifecycle_state=lifecycle,
                user_confirmed=True,
            )
        elif resolved.target_type == "create_decision":
            await self.record_user_fact(
                node_type=NodeType.DECISION,
                title=payload.get("title", resolved.summary),
                content=payload.get("rationale", ""),
                project_id=payload.get("project_id"),
                metadata={"approved_from": resolved.id, "proposed_by": resolved.proposed_by},
                source_id=f"approved:{resolved.proposed_by}",
            )
        return resolved

    async def reject_approval(self, approval_id: str) -> ApprovalItem:
        """Reject a queued proposal without mutating confirmed memory."""
        return await self.store.resolve_approval(approval_id, ApprovalStatus.REJECTED)

    async def save_checkpoint(self, checkpoint: WorkSessionCheckpoint) -> WorkSessionCheckpoint:
        """Persist a work-session checkpoint."""
        return await self.store.save_work_session(checkpoint)

    async def recover_context(
        self, project_id: str | None = None
    ) -> WorkSessionCheckpoint | None:
        """Retrieve the latest work-session checkpoint for context recovery."""
        return await self.store.get_latest_work_session(project_id=project_id)

    async def get_project_context(
        self,
        *,
        project_id: str | None = None,
        query: str | None = None,
        limit: int = 50,
    ) -> ProjectContextBundle:
        """Return project-scoped knowledge partitioned by epistemic status."""
        if query:
            nodes = await self.store.search(query, project_id=project_id, limit=limit)
        else:
            nodes = await self.store.list_nodes(project_id=project_id, limit=limit)

        bundle = ProjectContextBundle(
            project_id=project_id,
            latest_session=await self.store.get_latest_work_session(project_id=project_id),
        )
        for node in nodes:
            if node.epistemic_status == EpistemicStatus.CONFIRMED:
                bundle.confirmed.append(node)
            elif node.epistemic_status == EpistemicStatus.OBSERVED:
                bundle.observed.append(node)
            elif node.epistemic_status == EpistemicStatus.AGENT_REPORTED:
                bundle.agent_reported.append(node)
            elif node.epistemic_status == EpistemicStatus.HYPOTHESIS:
                bundle.hypotheses.append(node)
            elif node.epistemic_status == EpistemicStatus.UNKNOWN:
                bundle.unknowns.append(node)
        return bundle
