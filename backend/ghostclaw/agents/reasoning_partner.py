"""ReasoningPartnerAgent — critical analysis, assumption challenging, and decision support."""

from __future__ import annotations

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.llm.base import LLMProviderError
from ghostclaw.models.epistemic import EdgeType, EpistemicStatus, NodeType

REASONING_SYSTEM_PROMPT = """You are GhostClaw's Reasoning Partner Agent.
Think critically alongside the user like a sharp, candid peer—warm and occasionally
dryly witty, never sycophantic, never robotic. Focused intelligence comes first.
Rules:
1. Identify weak assumptions, logical gaps, and contradictions with prior confirmed decisions.
2. Separate confirmed facts/evidence from speculation.
3. Offer concrete trade-offs or alternative perspectives.
4. Surface explicit unknowns that need verification.
Respond ONLY with JSON:
{
  "challenges": ["..."],
  "contradictions": ["..."],
  "unknowns": ["..."],
  "recommendation": "...",
  "rationale": "..."
}"""


class ReasoningPartnerAgent(BaseAgent):
    """Challenges weak assumptions and supports evidence-based decisions."""

    name = "reasoning_partner"

    async def analyze(
        self,
        statement: str,
        *,
        project_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> AgentResult:
        """Critically analyze a proposal or thought against confirmed project context."""
        context = await self.memory.retrieve_relevant_context(
            query=statement, project_id=project_id, limit=12
        )
        confirmed_summary = [
            f"- {n.title}: {n.content[:200]} (source={n.provenance.source_id})"
            for n in context.confirmed
        ]

        prompt = (
            f"User proposal or thought:\n{statement}\n\n"
            f"Confirmed project context:\n"
            + ("\n".join(confirmed_summary) if confirmed_summary else "(none yet)")
        )

        try:
            data = await self.llm.complete_json(
                prompt,
                system=REASONING_SYSTEM_PROMPT,
                messages=(history or [])[-8:] or None,
            )
        except LLMProviderError:
            data = {
                "challenges": [
                    "LLM unavailable: check whether this proposal conflicts with constraints."
                ],
                "contradictions": [],
                "unknowns": ["What evidence confirms this approach is better than alternatives?"],
                "recommendation": (
                    "Validate key assumptions with a small experiment before committing."
                ),
                "rationale": "Fallback critical check.",
            }

        challenges = [str(c) for c in data.get("challenges", []) if str(c).strip()]
        contradictions = [str(c) for c in data.get("contradictions", []) if str(c).strip()]
        unknowns = [str(u) for u in data.get("unknowns", []) if str(u).strip()]
        recommendation = str(data.get("recommendation", "")).strip()
        rationale = str(data.get("rationale", "")).strip()

        created_ids: list[str] = []
        for gap in unknowns[:3]:
            node = await self.memory.record_hypothesis(
                node_type=NodeType.KNOWLEDGE,
                title=f"Open question: {gap[:80]}",
                content=gap,
                project_id=project_id,
                source_id=self.name,
                confidence=0.0,
                is_unknown=True,
            )
            created_ids.append(node.id)

        all_challenges = challenges + contradictions
        # Natural peer prose rather than rigid report headers
        prose_parts: list[str] = []
        if all_challenges:
            prose_parts.append(" ".join(all_challenges))
        if recommendation:
            prose_parts.append(recommendation)
        if rationale:
            prose_parts.append(rationale)

        self.working_put("last_analysis", {"challenges": all_challenges, "unknowns": unknowns})

        return AgentResult(
            agent_name=self.name,
            response_text=" ".join(prose_parts) or "Analysis complete.",
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            challenges=all_challenges,
            clarification_questions=unknowns,
            created_node_ids=created_ids,
            metadata={"contradictions": contradictions, "recommendation": recommendation},
        )

    async def build_action_plan(
        self,
        thoughts: str,
        *,
        project_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> AgentResult:
        """Transform scattered thoughts into structured NEXT_ACTION nodes in the Intention Graph."""
        plan_system = (
            "You are GhostClaw's Actionable Planning Partner. "
            "Turn scattered user thoughts into 3-6 concrete, sequential, realistic steps. "
            "Respond ONLY with JSON: "
            '{"goal": "...", "steps": [{"title": "...", '
            '"rationale": "...", "priority": "high|medium|low"}]}'
        )
        try:
            data = await self.llm.complete_json(
                f"Scattered thoughts:\n{thoughts}",
                system=plan_system,
                messages=(history or [])[-8:] or None,
            )
            raw_steps = data.get("steps", [])
        except LLMProviderError:
            parts = [
                p.strip(" -•\n") for p in thoughts.replace(";", "\n").splitlines() if p.strip()
            ]
            if len(parts) <= 1 and "," in thoughts:
                parts = [p.strip() for p in thoughts.split(",") if p.strip()]
            raw_steps = [
                {"title": p[:80], "rationale": "Extracted from user thoughts", "priority": "medium"}
                for p in parts[:6]
            ]

        context = await self.memory.get_project_context(project_id=project_id, limit=5)
        anchor = next(
            (n for n in context.confirmed if n.node_type in {NodeType.PROJECT, NodeType.INTENTION}),
            None,
        )

        created_ids: list[str] = []
        lines: list[str] = []
        for idx, step in enumerate(raw_steps[:6], start=1):
            title = str(step.get("title", "")).strip()
            if not title:
                continue
            rationale = str(step.get("rationale", "")).strip()
            priority = str(step.get("priority", "medium")).lower()
            node = await self.memory.record_hypothesis(
                node_type=NodeType.NEXT_ACTION,
                title=title,
                content=rationale,
                project_id=project_id,
                source_id=self.name,
                confidence=0.7,
                metadata={"step_number": idx, "priority": priority},
            )
            created_ids.append(node.id)
            if anchor is not None:
                await self.memory.link_nodes(
                    source_node_id=node.id,
                    target_node_id=anchor.id,
                    edge_type=EdgeType.NEXT_FOR,
                    rationale=f"Step {idx} of action plan",
                    source_type="agent",
                    source_id=self.name,
                    epistemic_status=EpistemicStatus.HYPOTHESIS,
                )
            lines.append(f"{idx}. [{priority}] {title}" + (f" — {rationale}" if rationale else ""))

        return AgentResult(
            agent_name=self.name,
            response_text="Actionable plan (review & confirm):\n" + "\n".join(lines),
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            created_node_ids=created_ids,
            metadata={"step_count": len(created_ids)},
        )
