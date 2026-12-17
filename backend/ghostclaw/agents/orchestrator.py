"""CentralOrchestrator — system-level coordinator for GhostClaw's multi-agent ecosystem."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ghostclaw.agents.base import AgentResult
from ghostclaw.agents.execution_agent import ExecutionAgent
from ghostclaw.agents.idea_connector import IdeaConnector
from ghostclaw.agents.intent_discovery import IntentDiscoveryAgent
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.proactive_agent import ProactiveIntelligenceAgent
from ghostclaw.agents.reasoning_partner import ReasoningPartnerAgent
from ghostclaw.agents.work_session_agent import WorkSessionAgent
from ghostclaw.execution.app_controller import DEFAULT_ALLOWED_APPS
from ghostclaw.llm.base import LLMClient, LLMProviderError
from ghostclaw.models.epistemic import ActionTier, EpistemicStatus, NodeType
from ghostclaw.ppi.engine import PerformanceIntelligenceEngine


class OrchestratorResponse(BaseModel):
    """Combined response returned by CentralOrchestrator."""

    reply: str
    routed_to: list[str] = Field(default_factory=list)
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS
    clarification_questions: list[str] = Field(default_factory=list)
    challenges: list[str] = Field(default_factory=list)
    approval_ids: list[str] = Field(default_factory=list)
    created_node_ids: list[str] = Field(default_factory=list)


class CentralOrchestrator:
    """Coordinates Intent Discovery, Reasoning, Proactive, Work Session, Execution, and Memory."""

    def __init__(self, *, llm: LLMClient, memory: MemoryAgent) -> None:
        self.llm = llm
        self.memory = memory
        self.intent_discovery = IntentDiscoveryAgent(llm=llm, memory=memory)
        self.reasoning_partner = ReasoningPartnerAgent(llm=llm, memory=memory)
        self.proactive = ProactiveIntelligenceAgent(llm=llm, memory=memory)
        self.work_session = WorkSessionAgent(llm=llm, memory=memory)
        self.execution = ExecutionAgent(llm=llm, memory=memory)
        self.idea_connector = IdeaConnector(llm=llm, memory=memory)
        self.ppi = PerformanceIntelligenceEngine(memory=memory, llm=llm)

    @staticmethod
    def _parse_action_intent(message: str) -> tuple[str, str, dict[str, object]] | None:
        """Detect explicit app-launch, URL-open, or media-control requests."""
        lower = message.strip().lower()

        if any(k in lower for k in ("play-pause", "pause music", "resume music", "play music")):
            return "media_control", "Toggle media playback", {"action": "play-pause"}
        if "next track" in lower or "next song" in lower:
            return "media_control", "Skip to next track", {"action": "next"}
        if "previous track" in lower or "previous song" in lower:
            return "media_control", "Go to previous track", {"action": "previous"}
        if "volume up" in lower or "louder" in lower:
            return "media_control", "Increase volume", {"action": "volume-up"}
        if "volume down" in lower or "quieter" in lower:
            return "media_control", "Decrease volume", {"action": "volume-down"}
        if any(k in lower for k in ("mute", "unmute")):
            return "media_control", "Toggle audio mute", {"action": "mute"}

        if lower.startswith(("take a note:", "note:", "write a note:")):
            body = message.split(":", maxsplit=1)[1].strip()
            if body:
                title = body[:50]
                return (
                    "save_note",
                    f"Save note '{title}'",
                    {"title": title, "content": body},
                )

        if lower.startswith(("open ", "launch ", "start ")):
            target = message.strip().split(maxsplit=1)[1].strip()
            target_lower = target.lower()
            if target_lower.startswith(("https://", "http://")):
                return "open_target", f"Open URL '{target}'", {"target": target}
            if target_lower in DEFAULT_ALLOWED_APPS:
                return "open_app", f"Launch '{target_lower}'", {"app_name": target_lower}

        return None

    @staticmethod
    def _select_mode(
        message: str,
    ) -> Literal[
        "onboard", "reason", "recover", "proactive", "plan", "connect", "ppi", "execute", "chat"
    ]:
        if CentralOrchestrator._parse_action_intent(message) is not None:
            return "execute"
        lower = message.lower()
        if any(k in lower for k in ("make a plan", "action plan", "turn this into steps", "plan:")):
            return "plan"
        if any(
            k in lower
            for k in (
                "weekly review",
                "performance review",
                "time allocation",
                "procrastinat",
                "bottleneck",
                "habit",
                "how am i doing",
            )
        ):
            return "ppi"
        if any(k in lower for k in ("recover", "resume", "working on", "left off", "unfinished")):
            return "recover"
        if any(k in lower for k in ("connect ideas", "link ideas", "related ideas", "connections")):
            return "connect"
        if any(k in lower for k in ("should i", "let's use", "decide", "trade-off", "compare")):
            return "reason"
        if any(k in lower for k in ("my goal", "i am building", "onboard", "i want to learn")):
            return "onboard"
        if any(k in lower for k in ("what next", "nudge", "proactive", "anything pending")):
            return "proactive"
        return "chat"

    @staticmethod
    def _from_agent_result(result: AgentResult) -> OrchestratorResponse:
        return OrchestratorResponse(
            reply=result.response_text,
            routed_to=[result.agent_name],
            epistemic_status=result.epistemic_status,
            clarification_questions=result.clarification_questions,
            challenges=result.challenges,
            approval_ids=result.approval_ids,
            created_node_ids=result.created_node_ids,
        )

    async def handle_user_message(
        self,
        message: str,
        *,
        project_id: str | None = None,
        mode: Literal[
            "auto",
            "onboard",
            "reason",
            "recover",
            "proactive",
            "plan",
            "connect",
            "ppi",
            "execute",
            "chat",
        ] = "auto",
    ) -> OrchestratorResponse:
        """Route a user request to the appropriate specialist(s) and synthesize a response."""
        selected = self._select_mode(message) if mode == "auto" else mode

        if selected == "execute":
            parsed = self._parse_action_intent(message)
            if parsed is not None:
                action_type, summary, payload = parsed
                return self._from_agent_result(
                    await self.execution.request_action(
                        action_type=action_type,
                        summary=summary,
                        payload=payload,
                        action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
                    )
                )

        if selected == "onboard":
            onboard_res = self._from_agent_result(
                await self.intent_discovery.onboard_step(message, project_id=project_id)
            )
            local_res = await self.proactive.suggest_local_resources(message, limit=4)
            if local_res.response_text:
                onboard_res.reply = f"{onboard_res.reply}\n\n{local_res.response_text}"
                onboard_res.routed_to.append(self.proactive.name)
            return onboard_res
        if selected == "reason":
            return self._from_agent_result(
                await self.reasoning_partner.analyze(message, project_id=project_id)
            )
        if selected == "recover":
            return self._from_agent_result(
                await self.work_session.summarize_for_recovery(project_id=project_id)
            )
        if selected == "proactive":
            return self._from_agent_result(
                await self.proactive.evaluate(project_id=project_id)
            )
        if selected == "plan":
            return self._from_agent_result(
                await self.reasoning_partner.build_action_plan(message, project_id=project_id)
            )
        if selected == "connect":
            return self._from_agent_result(
                await self.idea_connector.connect_ideas(project_id=project_id)
            )
        if selected == "ppi":
            review = await self.ppi.generate_weekly_review(project_id=project_id)
            return OrchestratorResponse(
                reply=review.narrative_summary,
                routed_to=["ppi_engine"],
                epistemic_status=review.epistemic_status,
                clarification_questions=review.clarification_questions,
            )

        # General contextual chat grounded in Intention Graph
        context = await self.memory.get_project_context(project_id=project_id, limit=10)
        confirmed = [n.title for n in context.confirmed]
        unknowns = [n.title for n in context.unknowns]
        prompt = (
            f"User message: {message}\n"
            f"Confirmed context: {confirmed}\n"
            f"Open unknowns: {unknowns}\n"
            "Respond helpfully, distinguish confirmed facts from hypotheses, "
            "and ask if anything important is unclear."
        )
        try:
            resp = await self.llm.complete(
                prompt,
                system=(
                    "You are GhostClaw, a sharp, warm, and grounded Personal Cognitive Partner. "
                    "Speak naturally like a thoughtful human collaborator—concise, direct, and "
                    "occasionally dryly witty, never robotic or overly formal. "
                    "Focused intelligence always comes first: distinguish confirmed facts from "
                    "hypotheses, and challenge weak assumptions constructively."
                ),
            )
            reply_text = resp.text.strip()
        except LLMProviderError as exc:
            reply_text = (
                f"LLM error ({exc}). Known confirmed items for this scope: {confirmed or 'none'}."
            )

        return OrchestratorResponse(
            reply=reply_text,
            routed_to=["orchestrator", "memory_agent"],
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            clarification_questions=unknowns[:2],
        )

    async def handle_observation(
        self,
        *,
        title: str,
        summary: str,
        source_id: str = "observer",
        project_id: str | None = None,
        ambiguous: bool = True,
    ) -> OrchestratorResponse:
        """Ingest an observation and trigger Intent Discovery if intent is ambiguous."""
        obs_node = await self.memory.record_observation(
            node_type=NodeType.RESOURCE,
            title=title,
            content=summary,
            project_id=project_id,
            source_type="observation",
            source_id=source_id,
        )

        if not ambiguous:
            return OrchestratorResponse(
                reply=f"Observed '{title}'.",
                routed_to=["memory_agent"],
                epistemic_status=EpistemicStatus.OBSERVED,
                created_node_ids=[obs_node.id],
            )

        clarify = await self.intent_discovery.clarify_observation(
            observation_title=title,
            observation_summary=summary,
            project_id=project_id,
        )
        res = self._from_agent_result(clarify)
        res.created_node_ids = [obs_node.id] + res.created_node_ids
        return res
