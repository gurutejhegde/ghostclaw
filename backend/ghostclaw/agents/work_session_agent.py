"""WorkSessionAgent — tracks work continuity and prepares context-recovery summaries."""

from __future__ import annotations

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.llm.base import LLMProviderError
from ghostclaw.models.epistemic import EpistemicStatus, WorkSessionCheckpoint


class WorkSessionAgent(BaseAgent):
    """Reconstructs work sequences and prevents interrupted work from being lost."""

    name = "work_session"

    async def record_checkpoint(
        self,
        *,
        project_id: str | None = None,
        active_intention: str = "",
        open_files: list[str] | None = None,
        open_tasks: list[str] | None = None,
        last_decision: str = "",
        next_actions: list[str] | None = None,
        summary: str = "",
    ) -> WorkSessionCheckpoint:
        """Persist a work-session checkpoint to Central Memory."""
        checkpoint = WorkSessionCheckpoint(
            project_id=project_id,
            active_intention=active_intention,
            open_files=open_files or [],
            open_tasks=open_tasks or [],
            last_decision=last_decision,
            next_actions=next_actions or [],
            summary=summary,
            epistemic_status=EpistemicStatus.OBSERVED,
        )
        self.working_put("latest_checkpoint_id", checkpoint.id)
        return await self.memory.save_checkpoint(checkpoint)

    async def summarize_for_recovery(
        self,
        *,
        project_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> AgentResult:
        """Generate a context-recovery summary for an interrupted work session."""
        bundle = await self.memory.get_project_context(project_id=project_id, limit=15)
        latest = bundle.latest_session

        if latest is None and not bundle.confirmed and not bundle.observed:
            return AgentResult(
                agent_name=self.name,
                response_text="No prior work session or project context found to recover.",
                epistemic_status=EpistemicStatus.UNKNOWN,
            )

        prompt = (
            "Summarize this work context so the user can resume immediately.\n"
            f"Latest checkpoint: {latest.model_dump() if latest else 'None'}\n"
            f"Confirmed intentions/decisions: {[n.title for n in bundle.confirmed]}\n"
            f"Recent observations: {[n.title for n in bundle.observed]}\n"
            f"Open unknowns: {[n.title for n in bundle.unknowns]}"
        )
        try:
            resp = await self.llm.complete(
                prompt,
                system=(
                    "You are GhostClaw's Work Session Recovery Agent. "
                    "Be concise, factual, and clearly distinguish confirmed state from unknowns."
                ),
                messages=(history or [])[-8:] or None,
            )
            summary_text = resp.text.strip()
        except LLMProviderError:
            parts: list[str] = []
            if latest:
                parts.append(f"Active intention: {latest.active_intention or 'Unspecified'}")
                if latest.open_tasks:
                    parts.append(f"Open tasks: {', '.join(latest.open_tasks)}")
                if latest.next_actions:
                    parts.append(f"Next actions: {', '.join(latest.next_actions)}")
                if latest.last_decision:
                    parts.append(f"Last decision: {latest.last_decision}")
            if bundle.unknowns:
                parts.append(
                    "Pending clarifications: " + ", ".join(u.title for u in bundle.unknowns[:3])
                )
            summary_text = "\n".join(parts) or "Context recovered."

        return AgentResult(
            agent_name=self.name,
            response_text=summary_text,
            epistemic_status=EpistemicStatus.OBSERVED,
            metadata={"checkpoint_id": latest.id if latest else None},
        )
