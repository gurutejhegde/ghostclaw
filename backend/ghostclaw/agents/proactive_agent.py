"""ProactiveIntelligenceAgent — surfaces timely, non-intrusive guidance."""

from __future__ import annotations

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.models.epistemic import EpistemicStatus
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.discovery import LocalResourceDiscovery


class ProactiveIntelligenceAgent(BaseAgent):
    """Evaluates shared context for neglected intentions, open gaps, and next steps."""

    name = "proactive_intelligence"

    async def suggest_local_resources(
        self,
        topic: str,
        *,
        limit: int = 5,
    ) -> AgentResult:
        """Identify locally indexed files, permitted workspaces, and tools for a topic."""
        discovery = LocalResourceDiscovery(self.memory, PermissionManager(self.memory.store))
        matches = await discovery.discover_for_topic(topic, limit=limit)
        if not matches:
            return AgentResult(
                agent_name=self.name,
                response_text="",
                epistemic_status=EpistemicStatus.OBSERVED,
                metadata={"matches": []},
            )

        lines = [f"- [{m.source_type}] {m.title} ({m.location}) — {m.reason}" for m in matches]
        return AgentResult(
            agent_name=self.name,
            response_text="Related local resources found:\n" + "\n".join(lines),
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            metadata={"matches": [m.model_dump(mode="json") for m in matches]},
        )

    async def evaluate(
        self,
        *,
        project_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> AgentResult:
        """Identify useful nudges without redefining user priorities."""
        del history  # accepted for consistent multi-turn specialist interface
        bundle = await self.memory.get_project_context(project_id=project_id, limit=25)
        suggestions: list[str] = []

        if bundle.unknowns:
            suggestions.append(
                f"You have {len(bundle.unknowns)} unresolved clarification(s), e.g.: "
                f"'{bundle.unknowns[0].title}'."
            )

        if bundle.observed and not bundle.confirmed:
            suggestions.append(
                f"I've observed {len(bundle.observed)} item(s) but no confirmed intention yet. "
                "Would you like to clarify what you're aiming for?"
            )

        if bundle.latest_session and bundle.latest_session.open_tasks:
            tasks = ", ".join(bundle.latest_session.open_tasks[:3])
            suggestions.append(f"Unfinished tasks from your last session: {tasks}.")

        if not suggestions:
            return AgentResult(
                agent_name=self.name,
                response_text="No urgent nudges—everything looks aligned.",
                epistemic_status=EpistemicStatus.OBSERVED,
                metadata={"nudge_count": 0},
            )

        return AgentResult(
            agent_name=self.name,
            response_text="\n".join(f"- {s}" for s in suggestions),
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            clarification_questions=suggestions,
            metadata={"nudge_count": len(suggestions)},
        )
