"""IdeaConnector — discovers and links related ideas across projects and sessions."""

from __future__ import annotations

import re

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.models.epistemic import EdgeType, EpistemicStatus, GraphNode, NodeType
from ghostclaw.observation.extractor import STOPWORDS

EXTRA_STOPWORDS = STOPWORDS | {
    "project", "build", "building", "create", "using", "notes", "idea", "ideas",
    "system", "local", "agent", "work", "task", "tasks", "make", "need",
}


def _extract_terms(node: GraphNode) -> set[str]:
    concepts = " ".join(str(c) for c in node.metadata.get("concepts", []))
    blob = f"{node.title} {node.content} {concepts}".lower()
    tokens = re.findall(r"[a-z][a-z0-9_-]{3,}", blob)
    return {t for t in tokens if t not in EXTRA_STOPWORDS}


class IdeaConnector(BaseAgent):
    """Links seemingly unrelated thoughts, projects, and resources via shared concepts."""

    name = "idea_connector"

    async def connect_ideas(
        self,
        *,
        project_id: str | None = None,
        min_shared_terms: int = 1,
        max_links: int = 10,
    ) -> AgentResult:
        """Scan Intention Graph nodes and create hypothesis RELATES_TO edges across projects."""
        all_nodes = await self.memory.store.list_nodes(limit=200)
        candidates = [
            n
            for n in all_nodes
            if n.node_type
            in {
                NodeType.PROJECT,
                NodeType.INTENTION,
                NodeType.KNOWLEDGE,
                NodeType.RESOURCE,
                NodeType.DECISION,
            }
        ]
        if len(candidates) < 2:
            return AgentResult(
                agent_name=self.name,
                response_text="Not enough nodes yet to discover cross-project connections.",
                epistemic_status=EpistemicStatus.OBSERVED,
            )

        term_map = {n.id: _extract_terms(n) for n in candidates}
        created_links: list[str] = []
        created_edge_ids: list[str] = []

        for i, left in enumerate(candidates):
            if project_id and left.project_id != project_id:
                continue
            left_neighbors, _ = await self.memory.store.get_neighbors(left.id, hops=1)
            already_linked = {nb.id for nb in left_neighbors}

            for right in candidates[i + 1 :]:
                if left.id == right.id or right.id in already_linked:
                    continue
                # Prioritize cross-project connections (or different node types)
                if left.project_id == right.project_id and left.node_type == right.node_type:
                    continue

                shared = sorted(term_map[left.id] & term_map[right.id])
                if len(shared) < min_shared_terms:
                    continue

                rationale = f"Shared concept(s): {', '.join(shared[:5])}"
                edge = await self.memory.link_nodes(
                    source_node_id=left.id,
                    target_node_id=right.id,
                    edge_type=EdgeType.RELATES_TO,
                    rationale=rationale,
                    source_type="agent",
                    source_id=self.name,
                    epistemic_status=EpistemicStatus.HYPOTHESIS,
                )
                already_linked.add(right.id)
                created_edge_ids.append(edge.id)
                created_links.append(
                    f"'{left.title}' ({left.project_id or 'global'}) <-> "
                    f"'{right.title}' ({right.project_id or 'global'}) [{rationale}]"
                )
                if len(created_links) >= max_links:
                    break
            if len(created_links) >= max_links:
                break

        if not created_links:
            return AgentResult(
                agent_name=self.name,
                response_text="No new cross-project idea connections found right now.",
                epistemic_status=EpistemicStatus.OBSERVED,
            )

        return AgentResult(
            agent_name=self.name,
            response_text="Discovered potential idea connections:\n"
            + "\n".join(f"- {ln}" for ln in created_links),
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            metadata={"edge_ids": created_edge_ids, "count": len(created_links)},
        )
