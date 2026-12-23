"""IntentDiscoveryAgent — establishes actual user intent via progressive clarification."""

from __future__ import annotations

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.llm.base import LLMProviderError
from ghostclaw.models.epistemic import EpistemicStatus, NodeType

ONBOARDING_SYSTEM_PROMPT = """You are GhostClaw's Intent Discovery Agent.
Your job is to understand the user's real projects, goals, and priorities without assuming intent.
Rules:
1. Extract only explicitly stated facts/projects/goals as confirmed_facts
   (list of {title, content, node_type}).
2. Ask at most 2 concise, progressive follow-up questions to clarify missing context.
3. Never invent intentions that the user did not state.
Respond ONLY with JSON:
{
  "confirmed_facts": [
    {"title": "...", "content": "...", "node_type": "project|intention|commitment"}
  ],
  "follow_up_questions": ["..."],
  "reply": "..."
}"""

CLARIFY_OBS_SYSTEM_PROMPT = """You are GhostClaw's Intent Discovery Agent.
Activity is evidence of what happened, NOT proof of why it happened.
Given an observed event and existing projects, formulate a single polite,
targeted clarification question and a tentative hypothesis (never confirmed).
Respond ONLY with JSON:
{
  "hypothesis": "...",
  "question": "..."
}"""


class IntentDiscoveryAgent(BaseAgent):
    """Conducts progressive onboarding and clarifies ambiguous observations."""

    name = "intent_discovery"

    async def onboard_step(
        self,
        user_message: str,
        *,
        project_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> AgentResult:
        """Process a user onboarding turn, recording confirmed facts and asking 1-2 follow-ups."""
        try:
            data = await self.llm.complete_json(
                f"User onboarding statement:\n{user_message}",
                system=ONBOARDING_SYSTEM_PROMPT,
                messages=(history or [])[-8:] or None,
            )
        except LLMProviderError:
            data = {
                "confirmed_facts": [
                    {
                        "title": user_message.strip()[:80],
                        "content": user_message.strip(),
                        "node_type": "intention",
                    }
                ],
                "follow_up_questions": [
                    "What is the most important outcome you want to achieve next?"
                ],
                "reply": "Got it—I've noted that as a confirmed starting point.",
            }

        created_ids: list[str] = []
        for fact in data.get("confirmed_facts", []):
            raw_type = str(fact.get("node_type", "intention")).lower()
            node_type = (
                NodeType(raw_type)
                if raw_type in {t.value for t in NodeType}
                else NodeType.INTENTION
            )
            node = await self.memory.record_user_fact(
                node_type=node_type,
                title=str(fact.get("title", "")).strip() or user_message[:60],
                content=str(fact.get("content", "")).strip(),
                project_id=project_id,
                source_id=self.name,
            )
            created_ids.append(node.id)

        questions = [str(q) for q in data.get("follow_up_questions", []) if str(q).strip()][:2]
        reply = str(data.get("reply", "")).strip() or "Thanks for sharing that."

        return AgentResult(
            agent_name=self.name,
            response_text=reply,
            epistemic_status=EpistemicStatus.CONFIRMED,
            clarification_questions=questions,
            created_node_ids=created_ids,
        )

    async def clarify_observation(
        self,
        *,
        observation_title: str,
        observation_summary: str,
        project_id: str | None = None,
    ) -> AgentResult:
        """Generate a clarification question for an ambiguous observation."""
        context = await self.memory.get_project_context(project_id=project_id, limit=10)
        known_titles = [n.title for n in context.confirmed]

        prompt = (
            f"Observation: {observation_title}\n"
            f"Details: {observation_summary}\n"
            f"Known confirmed projects/intentions: {known_titles}"
        )
        try:
            data = await self.llm.complete_json(prompt, system=CLARIFY_OBS_SYSTEM_PROMPT)
        except LLMProviderError:
            data = {
                "hypothesis": f"'{observation_title}' may relate to an active project.",
                "question": (
                    f"I noticed '{observation_title}'. Is this related to your current project, "
                    "independent learning, or just exploring?"
                ),
            }

        hypothesis_text = str(data.get("hypothesis", "")).strip()
        question_text = str(data.get("question", "")).strip()

        hyp_node = await self.memory.record_hypothesis(
            node_type=NodeType.INTENTION,
            title=f"Hypothesis: {observation_title}",
            content=hypothesis_text,
            project_id=project_id,
            source_id=self.name,
            confidence=0.45,
        )
        unk_node = await self.memory.record_hypothesis(
            node_type=NodeType.INTENTION,
            title=f"Clarify purpose of: {observation_title}",
            content=question_text,
            project_id=project_id,
            source_id=self.name,
            confidence=0.0,
            is_unknown=True,
        )

        return AgentResult(
            agent_name=self.name,
            response_text=question_text,
            epistemic_status=EpistemicStatus.UNKNOWN,
            clarification_questions=[question_text] if question_text else [],
            created_node_ids=[hyp_node.id, unk_node.id],
        )
