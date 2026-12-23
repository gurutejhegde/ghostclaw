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
    cross_project: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    memory_refs: list[dict[str, Any]] = Field(default_factory=list)
    latest_session: WorkSessionCheckpoint | None = None


_RETRIEVAL_STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "what", "when",
    "where", "which", "about", "your", "our", "are", "was", "were", "will", "would",
    "should", "could", "can", "did", "does", "not", "but", "into", "just", "like",
    "also", "very", "more", "some", "any", "all", "back", "still", "tell", "remind",
    "think", "thinking", "half", "want", "need", "know", "how", "why", "who",
})


def _query_terms(text: str) -> str:
    """Extract meaningful search keywords from natural-language input for FTS5."""
    import re

    tokens = [
        tok
        for tok in re.findall(r"[A-Za-z0-9_]{3,}", text.lower())
        if tok not in _RETRIEVAL_STOPWORDS
    ]
    # Deduplicate preserving order
    seen: set[str] = set()
    kept: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            kept.append(tok)
    return " ".join(kept[:10])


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
        elif resolved.target_type == "update_fact" and resolved.target_id:
            existing = await self.store.get_node(resolved.target_id)
            merged_meta = {
                **(existing.metadata if existing else {}),
                "approved_from": resolved.id,
                "proposed_by": resolved.proposed_by,
                "previous_title": existing.title if existing else None,
            }
            await self.store.update_node(
                resolved.target_id,
                title=payload.get("title"),
                content=payload.get("content"),
                epistemic_status=EpistemicStatus.CONFIRMED,
                confidence=1.0,
                metadata=merged_meta,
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

    async def retrieve_relevant_context(
        self,
        *,
        query: str,
        project_id: str | None = None,
        limit: int = 12,
        include_cross_project: bool = True,
        cross_project_limit: int = 3,
    ) -> ProjectContextBundle:
        """Hybrid retrieval combining FTS5 relevance, recency, 1-hop edges, and cross-project hits.

        Preserves strict project privacy boundaries: work_sessions from other projects
        are never returned, and cross-project nodes are separated and labeled by project_id.
        """
        bundle = ProjectContextBundle(
            project_id=project_id,
            latest_session=await self.store.get_latest_work_session(project_id=project_id),
        )
        seen_ids: set[str] = set()
        fts_query = _query_terms(query)
        reasons: dict[str, str] = {}
        ordered_nodes: list[GraphNode] = []

        def _add(node: GraphNode, reason: str) -> None:
            if node.id in seen_ids:
                return
            seen_ids.add(node.id)
            reasons[node.id] = reason
            ordered_nodes.append(node)

        # 1. Exact AND FTS5 hits in current project, then broader OR fallback
        if fts_query:
            exact = await self.store.search(fts_query, project_id=project_id, limit=limit)
            for node in exact:
                _add(node, "fts_match")
            if len(ordered_nodes) < max(3, limit // 2):
                broad = await self.store.search(
                    fts_query, project_id=project_id, limit=limit, match_any=True
                )
                for node in broad:
                    _add(node, "fts_match")

        # 2. Recent confirmed decisions/intentions/projects in current scope
        recent_confirmed = await self.store.list_nodes(
            project_id=project_id,
            epistemic_status=EpistemicStatus.CONFIRMED,
            limit=max(4, limit // 2),
        )
        for node in recent_confirmed:
            if len(ordered_nodes) >= limit:
                break
            _add(node, "recent_confirmed")

        # 3. 1-hop graph neighbors for the top 3 matched project nodes
        collected_edges: dict[str, GraphEdge] = {}
        for seed in list(ordered_nodes[:3]):
            neighbors, edges = await self.store.get_neighbors(
                seed.id, hops=1, project_id=project_id
            )
            for edge in edges:
                collected_edges[edge.id] = edge
            for nb in neighbors:
                if len(ordered_nodes) < limit + 3:
                    _add(nb, "graph_neighbor")
        bundle.edges = list(collected_edges.values())

        # 4. Partition in-project nodes by epistemic status
        for node in ordered_nodes:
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

        # 5. Strictly scoped cross-project matches (no work_sessions, labeled by project_id)
        if include_cross_project and project_id is not None and fts_query:
            all_hits = await self.store.search(
                fts_query, project_id=None, limit=cross_project_limit + 6, match_any=True
            )
            for node in all_hits:
                if node.project_id == project_id or node.id in seen_ids:
                    continue
                if node.node_type == NodeType.WORK_SESSION:
                    continue
                if node.epistemic_status not in {
                    EpistemicStatus.CONFIRMED,
                    EpistemicStatus.OBSERVED,
                }:
                    continue
                bundle.cross_project.append(node)
                seen_ids.add(node.id)
                reasons[node.id] = "cross_project"
                if len(bundle.cross_project) >= cross_project_limit:
                    break

        # 6. Structured memory references for trace/evaluation transparency
        for node in [*ordered_nodes, *bundle.cross_project]:
            bundle.memory_refs.append({
                "id": node.id,
                "title": node.title,
                "project_id": node.project_id,
                "node_type": node.node_type.value,
                "epistemic_status": node.epistemic_status.value,
                "source_type": node.provenance.source_type,
                "source_id": node.provenance.source_id,
                "confidence": node.confidence,
                "updated_at": node.provenance.updated_at.isoformat(),
                "match_reason": reasons.get(node.id, "context"),
            })
        return bundle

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
