"""First-class GhostClaw MCP Server (ghostclaw-mcp) for coding agent integration."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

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
    ) -> dict[str, Any]:
        """Retrieve project-scoped intentions, decisions, observations, hypotheses, and session."""
        scope = resolve_project_scope(project_id=project_id, repo_path=repo_path)
        bundle = await memory.get_project_context(project_id=scope, limit=50)
        return {
            "project_id": scope,
            "confirmed": [
                {"id": n.id, "type": n.node_type.value, "title": n.title, "content": n.content}
                for n in bundle.confirmed
            ],
            "observed": [
                {"id": n.id, "type": n.node_type.value, "title": n.title, "content": n.content}
                for n in bundle.observed
            ],
            "agent_reported": [
                {
                    "id": n.id,
                    "type": n.node_type.value,
                    "title": n.title,
                    "content": n.content,
                    "source": n.provenance.source_id,
                }
                for n in bundle.agent_reported
            ],
            "hypotheses": [
                {"id": n.id, "title": n.title, "content": n.content}
                for n in bundle.hypotheses
            ],
            "unknowns": [
                {"id": n.id, "title": n.title, "content": n.content}
                for n in bundle.unknowns
            ],
            "latest_session": (
                bundle.latest_session.model_dump(mode="json")
                if bundle.latest_session
                else None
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
