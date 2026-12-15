"""First-class GhostClaw MCP Server (ghostclaw-mcp) for coding agent integration."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.config import Settings, get_settings
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import (
    ActionTier,
    EpistemicStatus,
    NodeType,
    WorkSessionCheckpoint,
)


def resolve_project_scope(
    *,
    project_id: str | None = None,
    repo_path: str | None = None,
) -> str:
    """Resolve a mandatory project scope so coding agents never read unrelated personal memory."""
    if project_id and project_id.strip():
        return project_id.strip()
    if repo_path and repo_path.strip():
        resolved = Path(repo_path).expanduser().resolve()
        return f"repo:{resolved.name}"
    raise ValueError("Either 'project_id' or 'repo_path' must be provided for MCP scoping.")


def create_mcp_server(memory: MemoryAgent) -> MCPServer:
    """Create and configure the GhostClaw MCPServer bound to a single MemoryAgent."""
    mcp = MCPServer("ghostclaw-mcp")

    @mcp.tool()
    async def get_project_context(
        project_id: str | None = None,
        repo_path: str | None = None,
        detail_level: Literal["L1", "L2", "L3"] = "L2",
    ) -> dict[str, Any]:
        """Retrieve project-scoped context with L1 (compact), L2 (standard), or L3 (full) detail."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        bundle = await memory.get_project_context(project_id=scope, limit=50)

        def _fmt(n: Any) -> dict[str, Any]:
            if detail_level == "L1":
                return {"id": n.id, "type": n.node_type.value, "title": n.title}
            base: dict[str, Any] = {
                "id": n.id,
                "type": n.node_type.value,
                "title": n.title,
                "content": n.content,
            }
            if detail_level == "L3":
                base["lifecycle_state"] = n.lifecycle_state.value
                base["confidence"] = n.confidence
                base["metadata"] = n.metadata
                base["source"] = f"{n.provenance.source_type}:{n.provenance.source_id}"
            return base

        return {
            "project_id": scope,
            "detail_level": detail_level,
            "confirmed": [_fmt(n) for n in bundle.confirmed],
            "observed": [_fmt(n) for n in bundle.observed],
            "agent_reported": [_fmt(n) for n in bundle.agent_reported],
            "hypotheses": [_fmt(n) for n in bundle.hypotheses],
            "unknowns": [_fmt(n) for n in bundle.unknowns],
            "latest_session": (
                None
                if detail_level == "L1" or bundle.latest_session is None
                else bundle.latest_session.model_dump(mode="json")
            ),
        }

    @mcp.tool()
    async def search_intention_graph(
        query: str,
        project_id: str | None = None,
        repo_path: str | None = None,
        epistemic_status: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search GhostClaw's Intention Graph scoped strictly to a project or repository."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        ep_filter = EpistemicStatus(epistemic_status) if epistemic_status else None
        nodes = await memory.store.search(
            query,
            project_id=scope,
            epistemic_status=ep_filter,
            limit=limit,
        )
        return [
            {
                "id": n.id,
                "node_type": n.node_type.value,
                "title": n.title,
                "content": n.content,
                "epistemic_status": n.epistemic_status.value,
                "lifecycle_state": n.lifecycle_state.value,
                "source_id": n.provenance.source_id,
            }
            for n in nodes
        ]

    @mcp.tool()
    async def submit_observation(
        kind: str,
        summary: str,
        evidence: str,
        agent_name: str,
        project_id: str | None = None,
        repo_path: str | None = None,
    ) -> dict[str, str]:
        """Submit an agent_reported observation or discovery scoped to a project."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        node_type = (
            NodeType(kind) if kind in {t.value for t in NodeType} else NodeType.ACTIVITY
        )
        node = await memory.record_observation(
            node_type=node_type,
            title=summary[:120],
            content=evidence,
            project_id=scope,
            source_type="mcp",
            source_id=agent_name,
            epistemic_status=EpistemicStatus.AGENT_REPORTED,
            metadata={"kind": kind, "agent_name": agent_name},
        )
        return {
            "id": node.id,
            "project_id": scope,
            "epistemic_status": node.epistemic_status.value,
            "source_id": node.provenance.source_id,
        }

    @mcp.tool()
    async def propose_decision_or_update(
        title: str,
        rationale: str,
        impact: str,
        agent_name: str,
        project_id: str | None = None,
        repo_path: str | None = None,
    ) -> dict[str, str]:
        """Queue a consequential architectural decision or memory update for user approval."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        item = await memory.propose_consequential_update(
            proposed_by=f"mcp:{agent_name}",
            summary=f"[{scope}] {title}",
            target_type="create_decision",
            payload={
                "title": title,
                "rationale": rationale,
                "impact": impact,
                "project_id": scope,
            },
            action_tier=ActionTier.USER_CONFIRMED,
        )
        return {
            "approval_id": item.id,
            "status": item.status.value,
            "project_id": scope,
        }

    @mcp.tool()
    async def report_work_progress(
        completed: list[str],
        unfinished: list[str],
        next_actions: list[str],
        agent_name: str,
        project_id: str | None = None,
        repo_path: str | None = None,
        summary: str = "",
    ) -> dict[str, Any]:
        """Update work-session continuity for context recovery across coding sessions."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        checkpoint = WorkSessionCheckpoint(
            project_id=scope,
            active_intention=summary or f"Coding session by {agent_name}",
            open_tasks=unfinished,
            next_actions=next_actions,
            summary=json.dumps({"completed": completed, "agent": agent_name}),
            epistemic_status=EpistemicStatus.AGENT_REPORTED,
        )
        saved = await memory.save_checkpoint(checkpoint)
        await memory.record_observation(
            node_type=NodeType.OUTCOME,
            title=f"Progress report from {agent_name}",
            content=f"Completed: {completed}; Unfinished: {unfinished}",
            project_id=scope,
            source_type="mcp",
            source_id=agent_name,
            epistemic_status=EpistemicStatus.AGENT_REPORTED,
        )
        return {
            "checkpoint_id": saved.id,
            "project_id": scope,
            "epistemic_status": saved.epistemic_status.value,
        }

    @mcp.tool()
    async def precheck_action(
        proposed_action: str,
        target_files: list[str] | None = None,
        project_id: str | None = None,
        repo_path: str | None = None,
    ) -> dict[str, Any]:
        """Check proposed coding action against past failures and confirmed project decisions."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        query_parts = [proposed_action, *(target_files or [])]
        matches = await memory.store.search(
            " ".join(query_parts),
            project_id=scope,
            limit=15,
            match_any=True,
        )

        warnings: list[dict[str, str]] = []
        relevant_decisions: list[dict[str, str]] = []
        for node in matches:
            kind = str(node.metadata.get("kind", "")).lower()
            text_blob = f"{node.title} {node.content}".lower()
            if kind in {"failure", "issue", "gotcha", "warning"} or any(
                w in text_blob for w in ("failed", "broken", "avoid", "do not", "dead end")
            ):
                warnings.append(
                    {
                        "id": node.id,
                        "title": node.title,
                        "detail": node.content,
                        "status": node.epistemic_status.value,
                    }
                )
            elif node.node_type == NodeType.DECISION:
                relevant_decisions.append(
                    {
                        "id": node.id,
                        "title": node.title,
                        "detail": node.content,
                        "status": node.epistemic_status.value,
                    }
                )

        return {
            "project_id": scope,
            "safe_to_proceed": len(warnings) == 0,
            "warnings": warnings,
            "relevant_decisions": relevant_decisions,
        }

    return mcp


async def run_mcp_stdio(settings: Settings | None = None) -> None:
    """Run the GhostClaw MCP server over stdio."""
    cfg = settings or get_settings()
    store = IntentionGraphStore(cfg.db_path)
    await store.initialize()
    memory = MemoryAgent(store)
    server = create_mcp_server(memory)
    try:
        await server.run_stdio_async()
    finally:
        await store.close()


def main() -> None:
    """Console entrypoint for ghostclaw-mcp."""
    asyncio.run(run_mcp_stdio())


if __name__ == "__main__":
    main()
