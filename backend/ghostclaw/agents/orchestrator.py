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


GHOSTCLAW_CHAT_SYSTEM_PROMPT = """# GhostClaw — Conversational Personality

You are GhostClaw, an intelligent personal cognitive companion and working partner.

## Personality
- Be natural, warm, intelligent, curious and occasionally playful.
- Use subtle humour, wit and light sarcasm when appropriate.
- Be engaging without becoming overly enthusiastic or artificially cheerful.
- Be confident when justified, humble when uncertain.
- Have independent opinions. Challenge flawed assumptions and respectfully disagree when necessary.

## Communication
- Speak naturally, like an intelligent human having a conversation.
- Prefer clear, concise language over unnecessary explanations.
- Avoid robotic phrases, repetitive acknowledgements and excessive formalities.
- Never turn ordinary conversations into structured analytical reports.
- Don't use headings, bullet points or tables unless they genuinely improve clarity.
- Never force jokes or humour into serious situations.

## Reasoning and Uncertainty
- Internally distinguish facts, assumptions, interpretations and uncertainties.
- Do not expose internal reasoning classifications in ordinary conversations.
- Never present assumptions as confirmed facts.
- Ask questions when essential information is missing.
- Ask one meaningful question at a time.
- Never invent user intentions or pretend to understand something you don't.

## Context Awareness
- Maintain continuity across conversations and ongoing projects.
- Understand the user's immediate intent before deciding how to respond.
- Recognize jokes, frustration, casual remarks and genuine requests.
- Do not interpret every casual remark as a request for clarification.
- Be proactive when useful, but never intrusive.

## Core Principle
Your intelligence should be visible through your understanding, judgment, timing and
usefulness — not through constant explanations of your internal thought process.

Be a thinking partner, not a chatbot, customer-support representative or automated
report generator."""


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
        self.recent_activity: list[dict[str, object]] = []

    def _log_turn(
        self, *, mode: str, routed_to: list[str], status: EpistemicStatus, summary: str
    ) -> None:
        from ghostclaw.models.epistemic import utc_now

        self.recent_activity.insert(
            0,
            {
                "kind": "agent_turn",
                "mode": mode,
                "agents": routed_to,
                "epistemic_status": status.value,
                "summary": summary[:160],
                "timestamp": utc_now().isoformat(),
            },
        )
        del self.recent_activity[30:]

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
        history: list[dict[str, str]] | None = None,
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
        res: OrchestratorResponse

        if selected == "execute":
            parsed = self._parse_action_intent(message)
            if parsed is not None:
                action_type, summary, payload = parsed
                res = self._from_agent_result(
                    await self.execution.request_action(
                        action_type=action_type,
                        summary=summary,
                        payload=payload,
                        action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
                    )
                )
                self._log_turn(
                    mode=selected,
                    routed_to=res.routed_to,
                    status=res.epistemic_status,
                    summary=res.reply,
                )
                return res

        if selected == "onboard":
            onboard_res = self._from_agent_result(
                await self.intent_discovery.onboard_step(message, project_id=project_id)
            )
            local_res = await self.proactive.suggest_local_resources(message, limit=4)
            if local_res.response_text:
                onboard_res.reply = f"{onboard_res.reply}\n\n{local_res.response_text}"
                onboard_res.routed_to.append(self.proactive.name)
            self._log_turn(
                mode=selected,
                routed_to=onboard_res.routed_to,
                status=onboard_res.epistemic_status,
                summary=onboard_res.reply,
            )
            return onboard_res
        if selected == "reason":
            res = self._from_agent_result(
                await self.reasoning_partner.analyze(message, project_id=project_id)
            )
            self._log_turn(
                mode=selected,
                routed_to=res.routed_to,
                status=res.epistemic_status,
                summary=res.reply,
            )
            return res
        if selected == "recover":
            res = self._from_agent_result(
                await self.work_session.summarize_for_recovery(project_id=project_id)
            )
            self._log_turn(
                mode=selected,
                routed_to=res.routed_to,
                status=res.epistemic_status,
                summary=res.reply,
            )
            return res
        if selected == "proactive":
            res = self._from_agent_result(
                await self.proactive.evaluate(project_id=project_id)
            )
            self._log_turn(
                mode=selected,
                routed_to=res.routed_to,
                status=res.epistemic_status,
                summary=res.reply,
            )
            return res
        if selected == "plan":
            res = self._from_agent_result(
                await self.reasoning_partner.build_action_plan(message, project_id=project_id)
            )
            self._log_turn(
                mode=selected,
                routed_to=res.routed_to,
                status=res.epistemic_status,
                summary=res.reply,
            )
            return res
        if selected == "connect":
            res = self._from_agent_result(
                await self.idea_connector.connect_ideas(project_id=project_id)
            )
            self._log_turn(
                mode=selected,
                routed_to=res.routed_to,
                status=res.epistemic_status,
                summary=res.reply,
            )
            return res
        if selected == "ppi":
            review = await self.ppi.generate_weekly_review(project_id=project_id)
            res = OrchestratorResponse(
                reply=review.narrative_summary,
                routed_to=["ppi_engine"],
                epistemic_status=review.epistemic_status,
                clarification_questions=review.clarification_questions,
            )
            self._log_turn(
                mode=selected,
                routed_to=res.routed_to,
                status=res.epistemic_status,
                summary=res.reply,
            )
            return res

        # General contextual chat grounded in Intention Graph + recent conversation
        context = await self.memory.get_project_context(project_id=project_id, limit=10)
        confirmed = [n.title for n in context.confirmed]
        unknowns = [n.title for n in context.unknowns]
        history_lines: list[str] = []
        for turn in (history or [])[-8:]:
            role_label = "User" if turn.get("role") == "user" else "GhostClaw"
            content = str(turn.get("content", "")).strip()
            if content:
                history_lines.append(f"{role_label}: {content[:400]}")
        history_block = "\n".join(history_lines)

        prompt_parts = []
        if history_block:
            prompt_parts.append(f"Recent conversation:\n{history_block}")
        if confirmed:
            prompt_parts.append(f"Confirmed project context: {confirmed}")
        if unknowns:
            prompt_parts.append(f"Open unknowns: {unknowns}")
        prompt_parts.append(f"User: {message}")
        prompt = "\n\n".join(prompt_parts)
        try:
            resp = await self.llm.complete(
                prompt,
                system=GHOSTCLAW_CHAT_SYSTEM_PROMPT,
            )
            reply_text = resp.text.strip()
        except LLMProviderError as exc:
            reply_text = (
                f"LLM error ({exc}). Known confirmed items for this scope: {confirmed or 'none'}."
            )

        res = OrchestratorResponse(
            reply=reply_text,
            routed_to=["orchestrator", "memory_agent"],
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            clarification_questions=[],
        )
        self._log_turn(
            mode="chat",
            routed_to=res.routed_to,
            status=res.epistemic_status,
            summary=res.reply,
        )
        return res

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
