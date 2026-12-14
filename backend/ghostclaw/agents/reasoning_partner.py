"""ReasoningPartnerAgent — critical analysis, assumption challenging, and decision support."""

from __future__ import annotations

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.llm.base import LLMProviderError
from ghostclaw.models.epistemic import EpistemicStatus, NodeType

REASONING_SYSTEM_PROMPT = """You are GhostClaw's Reasoning Partner Agent.
Your role is to think critically alongside the user—NOT to agree by default or flatter them.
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
    ) -> AgentResult:
        """Critically analyze a proposal or thought against confirmed project context."""
        context = await self.memory.get_project_context(project_id=project_id, limit=15)
        confirmed_summary = [f"- {n.title}: {n.content}" for n in context.confirmed]

        prompt = (
            f"User proposal or thought:\n{statement}\n\n"
            f"Confirmed project context:\n"
            + ("\n".join(confirmed_summary) if confirmed_summary else "(none yet)")
        )

        try:
            data = await self.llm.complete_json(prompt, system=REASONING_SYSTEM_PROMPT)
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
        parts: list[str] = []
        if all_challenges:
            parts.append("Challenges:\n" + "\n".join(f"- {c}" for c in all_challenges))
        if recommendation:
            parts.append(f"Recommendation: {recommendation}")
        if rationale:
            parts.append(f"Rationale: {rationale}")

        self.working_put("last_analysis", {"challenges": all_challenges, "unknowns": unknowns})

        return AgentResult(
            agent_name=self.name,
            response_text="\n\n".join(parts) or "Analysis complete.",
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            challenges=all_challenges,
            clarification_questions=unknowns,
            created_node_ids=created_ids,
            metadata={"contradictions": contradictions, "recommendation": recommendation},
        )
