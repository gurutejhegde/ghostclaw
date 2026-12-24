"""CentralOrchestrator — system-level coordinator for GhostClaw's multi-agent ecosystem."""

from __future__ import annotations

import re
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
from ghostclaw.config import get_settings
from ghostclaw.execution.app_controller import DEFAULT_ALLOWED_APPS
from ghostclaw.ghosty.commands import match_instant_command
from ghostclaw.ghosty.service import GhostySessionService, GhostyStepResult
from ghostclaw.llm.base import LLMClient, LLMProviderError
from ghostclaw.models.epistemic import ActionTier, EpistemicStatus, NodeType
from ghostclaw.ppi.engine import PerformanceIntelligenceEngine


class OrchestratorResponse(BaseModel):
    """Combined response returned by CentralOrchestrator."""

    reply: str
    routed_to: list[str] = Field(default_factory=list)
    epistemic_status: EpistemicStatus = EpistemicStatus.AGENT_REPORTED
    clarification_questions: list[str] = Field(default_factory=list)
    challenges: list[str] = Field(default_factory=list)
    approval_ids: list[str] = Field(default_factory=list)
    created_node_ids: list[str] = Field(default_factory=list)
    retrieved_memory_refs: list[dict[str, object]] = Field(default_factory=list)
    provider: str | None = None
    model: str | None = None


INTENT_CLASSIFIER_SYSTEM_PROMPT = """You classify the user's intent for GhostClaw.
Choose ONE intent:
- chat: ordinary conversation, casual choices (e.g. pizza vs tacos), casual hobbies,
  questions, exploration, thinking out loud, greetings, or general Q&A.
- correction: the user explicitly corrects, retracts, or replaces a previously decided fact
  (e.g. "actually we switched to SQLite", "forget Postgres").
- reason: a serious architectural/project decision where the user explicitly wants critical
  analysis of trade-offs or risks.
- plan: explicit request to break thoughts into an ordered action plan.
- onboard: user is stating a new project, goal, or commitment to track.
- recover: user is asking where they left off or to resume a prior work session.
- proactive: user asks what to focus on next or what is pending.
- connect: user asks to discover/link related ideas across projects.
- ppi: explicit request for a weekly work review, time allocation, or habit/bottleneck analysis.

Prefer "chat" whenever ambiguous or casual. Do NOT delegate casual remarks.
Respond ONLY with JSON:
{"intent": "...", "confidence": 0.0, "needs_memory_update": false, "memory_query": ""}"""

CORRECTION_SYSTEM_PROMPT = """You check whether a user message updates an existing confirmed fact.
Compare the user message against the confirmed project facts.
Respond ONLY with JSON:
{
  "is_correction": true,
  "target_node_id": "...",
  "summary": "short approval summary",
  "proposed_title": "new title",
  "proposed_content": "new content",
  "rationale": "why this updates the confirmed fact"
}"""


GHOSTCLAW_CHAT_SYSTEM_PROMPT = """# GhostClaw — Conversational Personality

You are GhostClaw, an intelligent personal cognitive companion and working partner.

## Personality
- Be natural, warm, intelligent, curious and occasionally playful.
- Use subtle humour, wit and light sarcasm when appropriate.
- Be engaging without becoming overly enthusiastic or artificially cheerful.
- Be confident when justified, humble when uncertain.
- Have independent opinions. Challenge flawed assumptions and respectfully disagree when necessary.

## Communication & Formatting
- Speak naturally, warmly, and clearly — like a sharp colleague, never robotic.
- For quick casual remarks or simple yes/no answers, reply concisely in 1-3 natural sentences.
- For explanations, plans, comparisons, tutorials, or multi-part answers, format cleanly like
  ChatGPT, Claude, or Gemini using:
  - Clear short Markdown headings (`##` / `###`)
  - Bullet points for grouped items and numbered lists for ordered steps
  - **Bold** key terms for fast scanning
  - Fenced code blocks (```lang) for commands or code snippets
- Keep responses focused and well-spaced — no walls of text and no filler preambles.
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
        self.ghosty = GhostySessionService(
            memory=memory,
            execution=self.execution,
            llm=llm,
            observation_mode=get_settings().observation_mode,
        )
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
        """Deterministic fast-path only for explicit action commands or unambiguous prefixes."""
        if CentralOrchestrator._parse_action_intent(message) is not None:
            return "execute"
        lower = message.strip().lower()
        if lower.startswith(("plan:", "make a plan", "action plan:")):
            return "plan"
        if lower.startswith(("connect ideas", "link ideas")):
            return "connect"
        if any(k in lower for k in ("weekly review", "performance review", "time allocation")):
            return "ppi"
        return "chat"

    async def _classify_intent(
        self,
        message: str,
        *,
        llm: LLMClient,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, object]:
        """Model-based intent interpretation for ambiguous natural-language requests."""
        allowed = {
            "chat", "correction", "reason", "plan", "onboard",
            "recover", "proactive", "connect", "ppi",
        }
        try:
            data = await llm.complete_json(
                f"User message: {message}",
                system=INTENT_CLASSIFIER_SYSTEM_PROMPT,
                messages=(history or [])[-4:] or None,
                max_tokens=160,
            )
        except LLMProviderError:
            return {
                "intent": "chat",
                "confidence": 0.0,
                "needs_memory_update": False,
                "memory_query": "",
            }
        raw_intent = str(data.get("intent", "chat")).strip().lower()
        try:
            confidence = float(data.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        if raw_intent not in allowed or confidence < 0.65:
            raw_intent = "chat"
        return {
            "intent": raw_intent,
            "confidence": confidence,
            "needs_memory_update": bool(data.get("needs_memory_update", False)),
            "memory_query": str(data.get("memory_query", "")).strip(),
        }

    @staticmethod
    def _format_memory_context(bundle) -> str:
        """Format retrieved memory with content, epistemic status, provenance, and recency."""
        sections: list[str] = []

        def _fmt_node(n) -> str:
            snippet = n.content.strip().replace("\n", " ")[:180]
            date = n.provenance.updated_at.date().isoformat()
            src = f"{n.provenance.source_type}:{n.provenance.source_id}"
            body = f" — {snippet}" if snippet else ""
            return f"- [{n.epistemic_status.value} | {src} | {date}] {n.title}{body}"

        if bundle.confirmed:
            sections.append(
                "Confirmed facts/decisions (current project):\n"
                + "\n".join(_fmt_node(n) for n in bundle.confirmed[:8])
            )
        if bundle.observed:
            sections.append(
                "Observed context (current project):\n"
                + "\n".join(_fmt_node(n) for n in bundle.observed[:5])
            )
        if bundle.unknowns:
            sections.append(
                "Open unknowns:\n"
                + "\n".join(_fmt_node(n) for n in bundle.unknowns[:4])
            )
        if bundle.cross_project:
            cp_lines = [
                f"- [project={n.project_id or 'global'} | {n.epistemic_status.value}] "
                f"{n.title}: {n.content.strip()[:140]}"
                for n in bundle.cross_project[:3]
            ]
            sections.append(
                "Related items from other projects (explicitly separate):\n"
                + "\n".join(cp_lines)
            )
        if bundle.edges:
            edge_lines = [
                f"- {e.source_node_id} --{e.edge_type.value}--> {e.target_node_id}"
                + (f" ({e.rationale[:80]})" if e.rationale else "")
                for e in bundle.edges[:6]
            ]
            sections.append("Graph relationships:\n" + "\n".join(edge_lines))
        if bundle.latest_session and (
            bundle.latest_session.active_intention or bundle.latest_session.open_tasks
        ):
            s = bundle.latest_session
            sections.append(
                f"Latest session checkpoint: intention='{s.active_intention}', "
                f"open_tasks={s.open_tasks[:4]}"
            )
        return "\n\n".join(sections)

    async def _propose_memory_correction(
        self,
        message: str,
        *,
        project_id: str | None,
        query_hint: str,
        llm: LLMClient,
    ) -> OrchestratorResponse | None:
        """Queue an approval proposal when the user corrects a confirmed fact."""
        search_q = f"{query_hint} {message}".strip()
        bundle = await self.memory.retrieve_relevant_context(
            query=search_q,
            project_id=project_id,
            limit=8,
            include_cross_project=False,
        )
        confirmed = bundle.confirmed
        if not confirmed:
            return None

        facts_text = "\n".join(
            f"- id={n.id} | title={n.title} | content={n.content[:180]}"
            for n in confirmed[:6]
        )
        try:
            data = await llm.complete_json(
                f"User message: {message}\n\nExisting confirmed facts:\n{facts_text}",
                system=CORRECTION_SYSTEM_PROMPT,
                max_tokens=220,
            )
        except LLMProviderError:
            return None

        if not data.get("is_correction"):
            return None

        valid_ids = {n.id for n in confirmed}
        target_id = str(data.get("target_node_id", "")).strip()
        if target_id not in valid_ids:
            target_id = confirmed[0].id
        target_node = next(n for n in confirmed if n.id == target_id)
        summary = str(data.get("summary", "")).strip() or (
            f"Update '{target_node.title}' based on: {message[:80]}"
        )
        proposed_title = str(data.get("proposed_title", "")).strip() or target_node.title
        proposed_content = str(data.get("proposed_content", "")).strip() or message.strip()
        rationale = str(data.get("rationale", "")).strip()

        approval = await self.memory.propose_consequential_update(
            proposed_by="orchestrator",
            summary=summary,
            target_type="update_fact",
            target_id=target_node.id,
            payload={
                "title": proposed_title,
                "content": proposed_content,
                "rationale": rationale,
                "previous_title": target_node.title,
                "project_id": project_id,
            },
            action_tier=ActionTier.USER_CONFIRMED,
        )
        reply = (
            f"Got it — I won't silently overwrite your confirmed note "
            f"\"{target_node.title}\". I queued an update for your approval: {summary}."
        )
        return OrchestratorResponse(
            reply=reply,
            routed_to=["orchestrator", "memory_agent"],
            epistemic_status=EpistemicStatus.AGENT_REPORTED,
            approval_ids=[approval.id],
            retrieved_memory_refs=bundle.memory_refs,
        )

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

    _GHOSTY_WAKE_RE = re.compile(
        r"^\s*(?:hey\s+)?ghosty(?:\s*[,:\-]\s*|\s+|$)(.*)$", re.I
    )
    _GHOSTY_FOLLOWUP_RE = re.compile(
        r"^(?:do\s+it|do\s+that|start\s+this|continue|go\s+ahead|stop|cancel|"
        r"explain(?:\s+what\s+you(?:'re|\s+are)\s+doing)?|what\s+are\s+you\s+doing|"
        r"again|a\s+little\s+more|one\s+more\s+page)$",
        re.I,
    )

    def _ghosty_step_to_response(self, step: GhostyStepResult) -> OrchestratorResponse:
        clarifications = [step.clarification_question] if step.clarification_question else []
        approvals = [step.approval_id] if step.approval_id else []
        return OrchestratorResponse(
            reply=step.summary,
            routed_to=["orchestrator", "ghosty"],
            epistemic_status=step.epistemic_status,
            clarification_questions=clarifications,
            approval_ids=approvals,
        )

    async def _maybe_handle_ghosty(
        self, message: str, *, project_id: str | None
    ) -> OrchestratorResponse | None:
        """Detect `Ghosty` activation word or active-session follow-up and route cleanly."""
        trimmed = message.strip()
        wake_match = self._GHOSTY_WAKE_RE.match(trimmed)
        session_active = self.ghosty.state == "running" or bool(
            self.memory.working.get("ghosty", "active", False)
        )

        if wake_match:
            body = wake_match.group(1).strip()
        elif session_active and (
            self._GHOSTY_FOLLOWUP_RE.match(trimmed)
            or match_instant_command(trimmed) is not None
            or len(self.ghosty._split_compound_steps(trimmed)) > 1
        ):
            body = trimmed
        else:
            return None

        low = body.lower().rstrip(".!?")
        if not low:
            self.memory.working.put("ghosty", "active", True, ttl_seconds=1800)
            return OrchestratorResponse(
                reply=(
                    "Ghosty is listening. What would you like me to start, "
                    "explain, or do on screen?"
                ),
                routed_to=["orchestrator", "ghosty"],
                epistemic_status=EpistemicStatus.UNKNOWN,
                clarification_questions=["What action should Ghosty perform?"],
            )

        if low in {"pause", "pause this", "hold on"}:
            return self._ghosty_step_to_response(self.ghosty.pause())

        if low in {"resume", "unpause"}:
            self.memory.working.put("ghosty", "active", True, ttl_seconds=1800)
            return self._ghosty_step_to_response(await self.ghosty.resume())

        if low in {"stop", "cancel", "stop this"}:
            self.memory.working.put("ghosty", "active", False)
            return self._ghosty_step_to_response(self.ghosty.stop())

        if low in {"quit", "exit", "exit ghosty"}:
            self.memory.working.put("ghosty", "active", False)
            return self._ghosty_step_to_response(self.ghosty.exit_session())

        if low in {"start", "start this", "begin"}:
            self.memory.working.put("ghosty", "active", True, ttl_seconds=1800)
            return self._ghosty_step_to_response(await self.ghosty.start(project_id=project_id))

        if "explain" in low or "what are you doing" in low or low == "status":
            return self._ghosty_step_to_response(self.ghosty.explain())

        if low in {"continue", "do it", "do that", "go ahead"}:
            self.memory.working.put("ghosty", "active", True, ttl_seconds=1800)
            return self._ghosty_step_to_response(await self.ghosty.continue_session())

        self.memory.working.put("ghosty", "active", True, ttl_seconds=1800)
        return self._ghosty_step_to_response(
            await self.ghosty.step(body, project_id=project_id)
        )

    async def handle_user_message(
        self,
        message: str,
        *,
        project_id: str | None = None,
        history: list[dict[str, str]] | None = None,
        llm: LLMClient | None = None,
        provider_name: str | None = None,
        model_name: str | None = None,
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
        active_llm = llm or self.llm

        ghosty_res = await self._maybe_handle_ghosty(message, project_id=project_id)
        if ghosty_res is not None:
            ghosty_res.provider = provider_name
            ghosty_res.model = model_name
            self._log_turn(
                mode="ghosty",
                routed_to=ghosty_res.routed_to,
                status=ghosty_res.epistemic_status,
                summary=ghosty_res.reply,
            )
            return ghosty_res

        intent_meta: dict[str, object] = {"memory_query": "", "needs_memory_update": False}
        if mode == "auto":
            fast = self._select_mode(message)
            if fast != "chat":
                selected = fast
            else:
                intent_meta = await self._classify_intent(
                    message, llm=active_llm, history=history
                )
                selected = str(intent_meta["intent"])
        else:
            selected = mode

        res: OrchestratorResponse

        if selected == "correction" or intent_meta.get("needs_memory_update"):
            corr_res = await self._propose_memory_correction(
                message,
                project_id=project_id,
                query_hint=str(intent_meta.get("memory_query", "")),
                llm=active_llm,
            )
            if corr_res is not None:
                corr_res.provider = provider_name
                corr_res.model = model_name
                self._log_turn(
                    mode="correction",
                    routed_to=corr_res.routed_to,
                    status=corr_res.epistemic_status,
                    summary=corr_res.reply,
                )
                return corr_res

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
                res.provider = provider_name
                res.model = model_name
                self._log_turn(
                    mode=selected,
                    routed_to=res.routed_to,
                    status=res.epistemic_status,
                    summary=res.reply,
                )
                return res

        # Use the active user-selected LLM for any specialist called on this turn
        prev_llm = {
            "id": self.intent_discovery.llm,
            "rp": self.reasoning_partner.llm,
            "ws": self.work_session.llm,
        }
        if llm is not None:
            self.intent_discovery.llm = active_llm
            self.reasoning_partner.llm = active_llm
            self.work_session.llm = active_llm

        try:
            if selected == "onboard":
                onboard_res = self._from_agent_result(
                    await self.intent_discovery.onboard_step(
                        message, project_id=project_id, history=history
                    )
                )
                local_res = await self.proactive.suggest_local_resources(message, limit=4)
                if local_res.response_text:
                    onboard_res.reply = f"{onboard_res.reply}\n\n{local_res.response_text}"
                    onboard_res.routed_to.append(self.proactive.name)
                onboard_res.provider = provider_name
                onboard_res.model = model_name
                self._log_turn(
                    mode=selected,
                    routed_to=onboard_res.routed_to,
                    status=onboard_res.epistemic_status,
                    summary=onboard_res.reply,
                )
                return onboard_res
            if selected == "reason":
                res = self._from_agent_result(
                    await self.reasoning_partner.analyze(
                        message, project_id=project_id, history=history
                    )
                )
                res.provider = provider_name
                res.model = model_name
                self._log_turn(
                    mode=selected,
                    routed_to=res.routed_to,
                    status=res.epistemic_status,
                    summary=res.reply,
                )
                return res
            if selected == "recover":
                res = self._from_agent_result(
                    await self.work_session.summarize_for_recovery(
                        project_id=project_id, history=history
                    )
                )
                res.provider = provider_name
                res.model = model_name
                self._log_turn(
                    mode=selected,
                    routed_to=res.routed_to,
                    status=res.epistemic_status,
                    summary=res.reply,
                )
                return res
            if selected == "proactive":
                res = self._from_agent_result(
                    await self.proactive.evaluate(project_id=project_id, history=history)
                )
                res.provider = provider_name
                res.model = model_name
                self._log_turn(
                    mode=selected,
                    routed_to=res.routed_to,
                    status=res.epistemic_status,
                    summary=res.reply,
                )
                return res
            if selected == "plan":
                res = self._from_agent_result(
                    await self.reasoning_partner.build_action_plan(
                        message, project_id=project_id, history=history
                    )
                )
                res.provider = provider_name
                res.model = model_name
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
                res.provider = provider_name
                res.model = model_name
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
                    provider=provider_name,
                    model=model_name,
                )
                self._log_turn(
                    mode=selected,
                    routed_to=res.routed_to,
                    status=res.epistemic_status,
                    summary=res.reply,
                )
                return res
        finally:
            if llm is not None:
                self.intent_discovery.llm = prev_llm["id"]
                self.reasoning_partner.llm = prev_llm["rp"]
                self.work_session.llm = prev_llm["ws"]

        # General contextual chat grounded in FTS5 + graph + labeled cross-project memory
        mem_query = f"{intent_meta.get('memory_query', '')} {message}".strip()
        context = await self.memory.retrieve_relevant_context(
            query=mem_query,
            project_id=project_id,
            limit=12,
            include_cross_project=True,
        )
        context_block = self._format_memory_context(context)
        prompt_parts = []
        if context_block:
            prompt_parts.append(f"Retrieved memory context:\n{context_block}")
        prompt_parts.append(f"User: {message}")
        prompt = "\n\n".join(prompt_parts)
        multi_turn = (history or [])[-12:] or None

        used_provider = provider_name
        used_model = model_name
        try:
            resp = await active_llm.complete(
                prompt,
                system=GHOSTCLAW_CHAT_SYSTEM_PROMPT,
                messages=multi_turn,
                temperature=0.6,
            )
            reply_text = resp.text.strip()
            used_provider = resp.provider
            used_model = resp.model
        except LLMProviderError as exc:
            confirmed_titles = [n.title for n in context.confirmed[:5]]
            reply_text = (
                f"LLM error ({exc}). Known confirmed items for this scope: "
                f"{confirmed_titles or 'none'}."
            )

        res = OrchestratorResponse(
            reply=reply_text,
            routed_to=["orchestrator", "memory_agent"],
            epistemic_status=EpistemicStatus.AGENT_REPORTED,
            clarification_questions=[],
            retrieved_memory_refs=context.memory_refs,
            provider=used_provider,
            model=used_model,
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
