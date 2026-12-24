"""Unified Ghosty session service for screen perception, instant commands, and safe actions."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote_plus

from ghostclaw.ghosty.browser import (
    BrowserController,
    BrowserDiscovery,
    BrowserUnavailableError,
    detect_browsers,
)
from ghostclaw.ghosty.capture import (
    ChangeGate,
    FrameRing,
    ScreenFrame,
    capture_screen,
    encode_jpeg,
)
from ghostclaw.ghosty.commands import GhostyCommand, match_instant_command, parse_command_line
from ghostclaw.ghosty.desktop_driver import execute_linux_command
from ghostclaw.ghosty.intent import ContextLevel, HybridIntentRouter, RoutingDecision
from ghostclaw.ghosty.metrolist import MetrolistMCPClient
from ghostclaw.ghosty.narrator import narrate_action, sanitize_for_speech
from ghostclaw.ghosty.perception import (
    DesktopSnapshot,
    DisplayInfo,
    ScreenContext,
    detect_display_info,
    extract_ocr_data,
    inspect_atspi_tree,
)
from ghostclaw.ghosty.planner import TaskPlanner
from ghostclaw.ghosty.safety import SafetyVerdict, assess_command_safety
from ghostclaw.models.epistemic import ActionTier, ApprovalItem, EpistemicStatus

if TYPE_CHECKING:
    from ghostclaw.agents.execution_agent import ExecutionAgent
    from ghostclaw.agents.memory_agent import MemoryAgent
    from ghostclaw.llm.base import LLMClient

GhostyMode = Literal["dry_run", "guide", "live"]
GhostyState = Literal["idle", "running", "paused", "stopped", "error"]


@dataclass
class GhostyStepResult:
    """Outcome of a single Ghosty lifecycle or command step."""

    ok: bool
    state: GhostyState
    mode: GhostyMode
    summary: str
    command: str | None = None
    safety: SafetyVerdict | None = None
    approval_id: str | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None
    epistemic_status: EpistemicStatus = EpistemicStatus.OBSERVED
    frame_seq: int = 0
    error: str | None = None
    speech_text: str = ""
    verified: bool = False


@dataclass
class GhostyHistoryEntry:
    """Compact record of a Ghosty step for explain/continue context."""

    ts: float
    instruction: str
    command: str | None
    summary: str
    mode: GhostyMode


class GhostySessionService:
    """Single underlying capability shared by GUI, `ghosty` CLI, and conversational Ghosty."""

    def __init__(
        self,
        *,
        memory: MemoryAgent,
        execution: ExecutionAgent,
        llm: LLMClient | None = None,
        observation_mode: Literal["simulated", "real"] = "simulated",
        metrolist_mcp_url: str | None = None,
        metrolist_mcp_token: str | None = None,
        metrolist_launch_cmd: str | None = None,
    ) -> None:
        self.memory = memory
        self.execution = execution
        self.llm = llm
        self.observation_mode = observation_mode
        if metrolist_mcp_url is None and metrolist_mcp_token is None:
            from ghostclaw.config import get_settings

            _s = get_settings()
            metrolist_mcp_url = _s.metrolist_mcp_url
            metrolist_mcp_token = _s.metrolist_mcp_token
            if metrolist_launch_cmd is None:
                metrolist_launch_cmd = _s.metrolist_launch_cmd
        self.metrolist = MetrolistMCPClient(
            url=metrolist_mcp_url,
            token=metrolist_mcp_token,
        )
        self.metrolist_launch_cmd = (metrolist_launch_cmd or "").strip() or None
        self._metrolist_launched_at: float = 0.0

        self.state: GhostyState = "idle"
        self.mode: GhostyMode = "dry_run"
        self.project_id: str = "proj_gc"
        self.frame_ring = FrameRing(size=8)
        self.change_gate = ChangeGate()
        self.last_command: GhostyCommand | None = None
        self.last_scroll_dy: int | None = None
        self.last_search_query: str | None = None
        self.last_active_site: str | None = None
        self.last_summary: str = "Ghosty is idle."
        self.last_error: str | None = None
        self.pending_instruction: str | None = None
        self.active_task: str | None = None
        self.remaining_steps: list[str] = []
        db_path = getattr(getattr(memory, "store", None), "db_path", None)
        profile_dir = db_path.parent / "browser-profile" if db_path is not None else None
        self.browser = BrowserController(user_data_dir=profile_dir)
        self.display: DisplayInfo = detect_display_info()
        self.last_snapshot: DesktopSnapshot = DesktopSnapshot(display=self.display)
        self.screen_context: ScreenContext = ScreenContext(display=self.display)
        self.planner = TaskPlanner(llm=llm)
        self.router = HybridIntentRouter(
            frame_width=self.display.width,
            frame_height=self.display.height,
        )
        self.last_route: RoutingDecision | None = None
        self.history: list[GhostyHistoryEntry] = []
        self._active_task_handle: asyncio.Task[GhostyStepResult] | None = None
        self.current_step: int = 0
        self.total_steps: int = 0
        self._browser_cache: tuple[float, BrowserDiscovery] | None = None

    def _get_browser_discovery(self) -> BrowserDiscovery:
        """Cache browser/CDP discovery for 10s so fast status polls stay non-blocking."""
        now = time.monotonic()
        if self._browser_cache is not None and (now - self._browser_cache[0]) < 10.0:
            return self._browser_cache[1]
        disc = detect_browsers()
        self._browser_cache = (now, disc)
        return disc

    def status_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable snapshot of the active Ghosty session."""
        newest = self.frame_ring.newest()
        b_disc = self._get_browser_discovery()
        return {
            "state": self.state,
            "mode": self.mode,
            "project_id": self.project_id,
            "observation_mode": self.observation_mode,
            "automation_paused": self.execution.automation_paused,
            "frame_seq": self.frame_ring.seq,
            "frame_changes": self.frame_ring.changes,
            "display": {
                "width": self.display.width,
                "height": self.display.height,
                "scale": self.display.scale,
                "backend": self.display.backend,
            },
            "browser": {
                "installed": b_disc.installed,
                "running": b_disc.running,
                "cdp_available": b_disc.cdp_available,
                "attached_via": self.browser.attached_via,
                "url": self.screen_context.browser_url,
                "title": self.screen_context.browser_title,
            },
            "active_app": self.last_snapshot.active_app,
            "active_window": self.last_snapshot.active_window,
            "metrolist_configured": self.metrolist.is_configured,
            "element_count": len(self.last_snapshot.elements),
            "active_task": self.active_task,
            "current_step": self.current_step,
            "total_steps": self.total_steps,
            "pending_steps": len(self.remaining_steps),
            "latest_frame": (
                {
                    "seq": newest.seq,
                    "width": newest.width,
                    "height": newest.height,
                    "changed": newest.changed,
                    "source": newest.source,
                }
                if newest is not None
                else None
            ),
            "last_command": self.last_command.raw if self.last_command else None,
            "last_summary": self.last_summary,
            "last_error": self.last_error,
            "last_route": (
                {
                    "route": self.last_route.selected.route,
                    "intent": self.last_route.selected.intent,
                    "confidence": self.last_route.selected.confidence,
                    "evidence": self.last_route.selected.evidence,
                    "context_level": self.last_route.selected.context_level.value,
                    "llm_required": self.last_route.llm_required,
                    "latency_ms": self.last_route.latency_ms,
                }
                if self.last_route is not None
                else None
            ),
            "history_count": len(self.history),
        }

    def capture_once(self) -> ScreenFrame:
        """Capture a screen frame (simulated by default) through ChangeGate + FrameRing."""
        real = self.observation_mode == "real"
        try:
            img, source = capture_screen(real=real)
        except RuntimeError as exc:
            # Fall back cleanly on headless/Wayland compositors instead of throwing 500
            self.last_error = str(exc)
            img, source = capture_screen(real=False)
        now = time.time()
        keep, changed, score = self.change_gate.check(img, now)
        jpeg = encode_jpeg(img)
        frame = ScreenFrame(
            jpeg=jpeg,
            width=img.width,
            height=img.height,
            t=now,
            changed=changed,
            diff_score=score,
            source=source,
            summary=f"{source} {img.width}x{img.height} (diff={score:.1f})",
        )
        if keep or self.frame_ring.newest() is None:
            return self.frame_ring.push(frame)
        newest = self.frame_ring.newest()
        return newest if newest is not None else self.frame_ring.push(frame)

    async def start(
        self,
        *,
        mode: GhostyMode | None = None,
        project_id: str | None = None,
        capture_on_start: bool | None = None,
    ) -> GhostyStepResult:
        """Start or resume a Ghosty live session (real screenshots are on-demand only)."""
        if mode is not None:
            self.mode = mode
        if project_id is not None:
            self.project_id = project_id
        self.last_error = None
        should_capture = (
            self.observation_mode == "simulated" if capture_on_start is None else capture_on_start
        )
        frame: ScreenFrame | None = None
        if should_capture:
            try:
                frame = self.capture_once()
            except RuntimeError as exc:
                self.state = "error"
                self.last_error = str(exc)
                self.last_summary = f"Ghosty failed to start: {exc}"
                return GhostyStepResult(
                    ok=False,
                    state=self.state,
                    mode=self.mode,
                    summary=self.last_summary,
                    error=str(exc),
                    epistemic_status=EpistemicStatus.OBSERVED,
                )

        self.state = "running"
        if frame is not None:
            self.last_summary = (
                f"Ghosty started in {self.mode} mode ({frame.source} frame #{frame.seq}, "
                f"{frame.width}x{frame.height})."
            )
            seq = frame.seq
        else:
            self.last_summary = f"Ghosty started in {self.mode} mode (on-demand capture)."
            seq = self.frame_ring.seq
        return GhostyStepResult(
            ok=True,
            state=self.state,
            mode=self.mode,
            summary=self.last_summary,
            frame_seq=seq,
            epistemic_status=EpistemicStatus.OBSERVED,
        )

    def pause(self) -> GhostyStepResult:
        """Pause Ghosty while preserving active task and context for resume."""
        if self.state == "running":
            self.state = "paused"
        self.last_summary = "Ghosty paused (task context preserved)."
        return GhostyStepResult(
            ok=True,
            state=self.state,
            mode=self.mode,
            summary=self.last_summary,
            speech_text=narrate_action(state="paused"),
            epistemic_status=EpistemicStatus.CONFIRMED,
        )

    async def resume(self) -> GhostyStepResult:
        """Resume a paused Ghosty session with preserved context and remaining steps."""
        if self.state != "running":
            self.state = "running"
        if self.remaining_steps:
            next_steps = list(self.remaining_steps)
            self.remaining_steps.clear()
            return await self._run_steps(next_steps)
        self.last_summary = "Ghosty resumed."
        return GhostyStepResult(
            ok=True,
            state=self.state,
            mode=self.mode,
            summary=self.last_summary,
            speech_text="Ghosty resumed.",
            epistemic_status=EpistemicStatus.CONFIRMED,
        )

    def stop(self) -> GhostyStepResult:
        """Immediately stop the active task, cancel pending instructions, and reset."""
        self.state = "stopped"
        if self._active_task_handle is not None and not self._active_task_handle.done():
            self._active_task_handle.cancel()
        self._active_task_handle = None
        self.pending_instruction = None
        self.remaining_steps.clear()
        self.active_task = None
        self.current_step = 0
        self.total_steps = 0
        self.last_command = None
        self.last_summary = "Ghosty stopped."
        return GhostyStepResult(
            ok=True,
            state=self.state,
            mode=self.mode,
            summary=self.last_summary,
            speech_text=narrate_action(state="stopped"),
            epistemic_status=EpistemicStatus.CONFIRMED,
        )

    def exit_session(self) -> GhostyStepResult:
        """Exit Ghosty completely and clear session history."""
        self.stop()
        self.state = "idle"
        self.history.clear()
        self.last_summary = "Exited Ghosty."
        return GhostyStepResult(
            ok=True,
            state=self.state,
            mode=self.mode,
            summary=self.last_summary,
            speech_text="Ghosty closed.",
            epistemic_status=EpistemicStatus.CONFIRMED,
        )

    def explain(self) -> GhostyStepResult:
        """Explain what Ghosty is currently doing and its recent steps."""
        recent = self.history[-3:]
        if not recent:
            msg = (
                f"Ghosty is currently {self.state} in {self.mode} mode "
                f"({self.frame_ring.seq} frame(s) captured). No commands executed yet."
            )
        else:
            steps = "; ".join(f"`{h.command or h.instruction}` -> {h.summary}" for h in recent)
            msg = (
                f"Ghosty is {self.state} in {self.mode} mode ({self.frame_ring.seq} frame(s)). "
                f"Recent activity: {steps}"
            )
        return GhostyStepResult(
            ok=True,
            state=self.state,
            mode=self.mode,
            summary=msg,
            frame_seq=self.frame_ring.seq,
            epistemic_status=EpistemicStatus.OBSERVED,
        )

    async def continue_session(self) -> GhostyStepResult:
        """Continue the active operation or repeat the last command; ask if ambiguous."""
        if self.pending_instruction:
            instr = self.pending_instruction
            self.pending_instruction = None
            return await self.step(instr)
        if self.last_command is not None:
            return await self.step(self.last_command.raw)
        return GhostyStepResult(
            ok=False,
            state=self.state,
            mode=self.mode,
            summary="There is no active Ghosty task to continue yet. What would you like me to do?",
            needs_clarification=True,
            clarification_question="Which action or app should Ghosty work on?",
            epistemic_status=EpistemicStatus.UNKNOWN,
        )

    @staticmethod
    def _split_compound_steps(instruction: str) -> list[str]:
        """Split simple compound requests (e.g. 'Go back and open a new tab') into steps."""
        parts = [
            p.strip()
            for p in re.split(r"\s+(?:and\s+then|then|and)\s+|;\s*", instruction, flags=re.I)
            if p.strip()
        ]
        if len(parts) > 1 and all(match_instant_command(p) is not None for p in parts):
            return parts
        return [instruction]

    async def _refresh_screen_context(self, frame: ScreenFrame) -> ScreenContext:
        """Build structured ScreenContext from Browser DOM, AT-SPI2, and optional OCR."""
        self.last_snapshot = inspect_atspi_tree(self.display)
        if (
            self.observation_mode == "real"
            and frame.source not in {"simulated", "none"}
            and frame.jpeg
        ):
            import io

            from PIL import Image

            img = Image.open(io.BytesIO(frame.jpeg))
            ocr_text, ocr_words = extract_ocr_data(img)
            self.last_snapshot.ocr_text = ocr_text
            self.last_snapshot.ocr_words = ocr_words

        ctx = ScreenContext(
            active_app=self.last_snapshot.active_app,
            active_window=self.last_snapshot.active_window,
            display=self.display,
            elements=self.last_snapshot.elements,
            ocr_words=self.last_snapshot.ocr_words,
            ocr_text=self.last_snapshot.ocr_text,
        )
        if self.browser.is_connected:
            try:
                bctx = await self.browser.get_page_context()
                ctx.browser_url = bctx.url
                ctx.browser_title = bctx.title
                ctx.browser_elements = [
                    f"[{e.index}] {e.role} '{e.label}'" for e in bctx.elements[:15]
                ]
                ctx.youtube_videos = [f"[{v.index}] {v.title}" for v in bctx.youtube_videos[:8]]
                ctx.browser_backend = bctx.backend
                ctx.human_gate = bctx.human_gate
            except Exception:  # noqa: BLE001
                pass
        self.screen_context = ctx
        return ctx

    async def step(
        self,
        instruction: str,
        *,
        mode: GhostyMode | None = None,
        project_id: str | None = None,
    ) -> GhostyStepResult:
        """Process a single or compound instruction: Understand -> Plan -> Execute -> Verify."""
        if self.execution.automation_paused:
            return GhostyStepResult(
                ok=False,
                state="paused",
                mode=self.mode,
                summary=(
                    "Automation is paused by the GhostClaw kill switch. "
                    "Resume it before running Ghosty actions."
                ),
                epistemic_status=EpistemicStatus.CONFIRMED,
            )

        if mode is not None:
            self.mode = mode
        if project_id is not None:
            self.project_id = project_id

        if self.state == "paused":
            return GhostyStepResult(
                ok=False,
                state="paused",
                mode=self.mode,
                summary="Ghosty is paused. Resume to continue.",
                speech_text=narrate_action(state="paused"),
                epistemic_status=EpistemicStatus.CONFIRMED,
            )

        if self.state in {"idle", "stopped"}:
            started = await self.start(mode=self.mode, project_id=self.project_id)
            if not started.ok:
                return started

        self.active_task = instruction

        # Natural conversational follow-up for a pending clarification question
        clean_low = instruction.strip().lower().rstrip(".!?")
        if self.pending_instruction:
            affirmatives = {
                "yes", "yeah", "yep", "yup", "sure", "ok", "okay",
                "do it", "go ahead", "that one", "correct", "right", "please do",
            }
            negatives = {"no", "nope", "nah", "cancel", "never mind", "nevermind", "skip", "stop"}
            if clean_low in affirmatives:
                instruction = self.pending_instruction
                self.pending_instruction = None
            elif clean_low in negatives:
                self.pending_instruction = None
                self.last_summary = "Okay, skipped it."
                return GhostyStepResult(
                    ok=True,
                    state=self.state,
                    mode=self.mode,
                    summary=self.last_summary,
                    speech_text=self.last_summary,
                    epistemic_status=EpistemicStatus.CONFIRMED,
                )
            else:
                self.pending_instruction = None

        # Only split compound inputs when EVERY sub-clause is a safe FAST candidate
        # (e.g. "open metrolist and play Believer", "go back and open a new tab").
        # Semantic/multi-step browser workflows go intact to the LLM planner.
        parts = [
            p.strip()
            for p in re.split(r"\s+(?:and\s+then|then|and)\s+", instruction, flags=re.I)
            if p.strip()
        ]
        if len(parts) > 1 and all(
            self.router.route(p, mode=self.mode).selected.route == "fast" for p in parts
        ):
            steps = parts
        else:
            steps = [instruction]
        task = asyncio.create_task(self._run_steps(steps))
        self._active_task_handle = task
        try:
            return await task
        except asyncio.CancelledError:
            self.last_summary = "Ghosty task cancelled."
            return GhostyStepResult(
                ok=False,
                state="stopped",
                mode=self.mode,
                summary=self.last_summary,
                speech_text=narrate_action(state="stopped"),
                epistemic_status=EpistemicStatus.CONFIRMED,
            )
        finally:
            if self._active_task_handle is task:
                self._active_task_handle = None

    async def _run_steps(
        self, steps: list[str], *, from_planner: bool = False
    ) -> GhostyStepResult:
        """Execute one or more sequential steps with pause/stop checks and verification."""
        last_res: GhostyStepResult | None = None
        summaries: list[str] = []
        self.total_steps = len(steps)
        for idx, sub_instr in enumerate(steps):
            self.current_step = idx + 1
            if self.state in {"paused", "stopped", "idle"}:
                self.remaining_steps = steps[idx:]
                return last_res or GhostyStepResult(
                    ok=False,
                    state=self.state,
                    mode=self.mode,
                    summary=f"Task {self.state}.",
                )
            self._from_planner_active = from_planner
            try:
                last_res = await self._execute_single_step(sub_instr)
            finally:
                self._from_planner_active = False
            summaries.append(last_res.summary)
            if not last_res.ok or last_res.approval_id or last_res.needs_clarification:
                if idx + 1 < len(steps):
                    self.remaining_steps = steps[idx + 1 :]
                return last_res
        if len(summaries) > 1 and last_res is not None:
            last_res.summary = " → ".join(summaries)
        self.current_step = 0
        self.total_steps = 0
        return last_res or GhostyStepResult(
            ok=False, state=self.state, mode=self.mode, summary="No steps executed."
        )

    async def _execute_single_step(self, instruction: str) -> GhostyStepResult:
        """Route via HybridIntentRouter (FAST / LLM / CLARIFY), execute, and verify."""
        from_planner = bool(getattr(self, "_from_planner_active", False))
        frame = self.frame_ring.newest()
        fw = frame.width if frame is not None else self.display.width
        fh = frame.height if frame is not None else self.display.height
        self.router.frame_width = fw
        self.router.frame_height = fh

        cmd: GhostyCommand | None = None
        needed_ctx = ContextLevel.L1_ACTIVE_TAB

        if from_planner:
            cmd = parse_command_line(instruction)
            needed_ctx = ContextLevel.L1_ACTIVE_TAB
        else:
            active_site = (
                "youtube"
                if "youtube.com" in (self.screen_context.browser_url or "").lower()
                else self.last_active_site
            )
            decision = self.router.route(
                instruction,
                mode=self.mode,
                last_scroll_dy=self.last_scroll_dy,
                has_active_tabs=self.browser.is_connected,
                has_last_video_context=bool(self.screen_context.youtube_videos),
                active_site=active_site,
                last_search_query=self.last_search_query,
            )
            self.last_route = decision
            needed_ctx = decision.selected.context_level

            if decision.selected.route == "clarify":
                self.pending_instruction = instruction
                q_text = (
                    decision.selected.clarification_question
                    or "What exact action should Ghosty perform?"
                )
                self.last_summary = q_text
                return GhostyStepResult(
                    ok=False,
                    state=self.state,
                    mode=self.mode,
                    summary=q_text,
                    needs_clarification=True,
                    clarification_question=q_text,
                    speech_text=sanitize_for_speech(q_text),
                    frame_seq=frame.seq if frame is not None else self.frame_ring.seq,
                    epistemic_status=EpistemicStatus.UNKNOWN,
                )

            if decision.selected.route == "fast":
                cmd = decision.selected.to_command()

        # Selective L0-L4 context loading: L0 commands skip OS screenshot/OCR/AT-SPI.
        # If a browser is already connected, still run a fast human-gate check (no CAPTCHA bypass).
        is_music = cmd is not None and cmd.verb.startswith("music_")
        if not is_music and (
            needed_ctx != ContextLevel.L0_SESSION
            or (self.browser.is_connected and cmd is not None and cmd.verb != "list_tabs")
        ):
            if frame is None:
                if self.observation_mode == "simulated":
                    frame = self.capture_once()
                else:
                    # Do not flash a Wayland screenshot on simple commands; refresh DOM/AT-SPI only
                    frame = ScreenFrame(
                        jpeg=b"",
                        width=self.display.width,
                        height=self.display.height,
                        t=time.time(),
                        changed=False,
                        diff_score=0.0,
                        source="none",
                    )
            ctx = await self._refresh_screen_context(frame)
            if ctx.human_gate:
                self.state = "paused"
                msg = (
                    f"Paused: {ctx.human_gate} detected in the browser. "
                    "Please complete it directly, then resume Ghosty."
                )
                self.last_summary = msg
                return GhostyStepResult(
                    ok=False,
                    state="paused",
                    mode=self.mode,
                    summary=msg,
                    speech_text=sanitize_for_speech(msg),
                    frame_seq=frame.seq,
                    epistemic_status=EpistemicStatus.OBSERVED,
                )
        frame_seq = frame.seq if frame is not None else self.frame_ring.seq

        if cmd is None:
            plan = await self.planner.plan(
                instruction,
                mode=self.mode,
                context=self.screen_context,
                recent_actions=[h.command or h.instruction for h in self.history[-4:]],
            )
            if len(plan.steps) > 1:
                return await self._run_steps([s.command for s in plan.steps], from_planner=True)
            if len(plan.steps) == 1:
                cmd = plan.steps[0].parsed
            elif plan.say and not plan.clarify:
                self.last_summary = plan.say
                return GhostyStepResult(
                    ok=True,
                    state=self.state,
                    mode=self.mode,
                    summary=plan.say,
                    speech_text=sanitize_for_speech(plan.say),
                    frame_seq=frame_seq,
                    epistemic_status=EpistemicStatus.HYPOTHESIS,
                )
            else:
                self.pending_instruction = instruction
                q_text = plan.clarify or "What exact action should Ghosty perform?"
                return GhostyStepResult(
                    ok=False,
                    state=self.state,
                    mode=self.mode,
                    summary=plan.say or (
                        f'I\'m not sure what action you want for "{instruction}". {q_text}'
                    ),
                    needs_clarification=True,
                    clarification_question=q_text,
                    speech_text=sanitize_for_speech(q_text),
                    frame_seq=frame_seq,
                    epistemic_status=EpistemicStatus.UNKNOWN,
                )

        verdict = assess_command_safety(cmd, mode=self.mode)
        if verdict.decision == "deny":
            self.last_summary = f"Blocked `{cmd.raw}`: {verdict.reason}"
            return GhostyStepResult(
                ok=False,
                state=self.state,
                mode=self.mode,
                summary=self.last_summary,
                command=cmd.raw,
                safety=verdict,
                frame_seq=frame_seq,
                epistemic_status=EpistemicStatus.CONFIRMED,
            )

        if verdict.decision == "confirm":
            item = ApprovalItem(
                action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
                target_type="ghosty_command",
                target_id=cmd.verb,
                proposed_by="ghosty",
                summary=f"Ghosty ({self.mode}): {cmd.raw} — {verdict.reason}",
                payload={"verb": cmd.verb, "args": cmd.args, "raw": cmd.raw},
            )
            await self.memory.store.create_approval(item)
            self.last_command = cmd
            self.last_summary = f"Queued `{cmd.raw}` for your approval ({item.id})."
            return GhostyStepResult(
                ok=True,
                state=self.state,
                mode=self.mode,
                summary=self.last_summary,
                command=cmd.raw,
                safety=verdict,
                approval_id=item.id,
                frame_seq=frame_seq,
                epistemic_status=EpistemicStatus.HYPOTHESIS,
            )

        # verdict.decision == "allow"
        if cmd.verb == "scroll":
            self.last_scroll_dy = int(cmd.args.get("dy", 0))  # type: ignore[arg-type]
        elif cmd.verb in {"search_google", "search_youtube"}:
            q_val = str(cmd.args.get("query", "")).strip()
            if q_val:
                self.last_search_query = q_val
            if cmd.verb == "search_youtube":
                self.last_active_site = "youtube"
            elif cmd.verb == "search_google":
                self.last_active_site = "google"
        elif cmd.verb == "navigate":
            url_low = str(cmd.args.get("url", "")).lower()
            if "youtube.com" in url_low:
                self.last_active_site = "youtube"
            elif "google.com" in url_low:
                self.last_active_site = "google"
        self.last_command = cmd

        verified = False
        action_ok = True
        if self.mode in {"dry_run", "guide"}:
            summary = f"[{self.mode}] Planned `{cmd.raw}` (no OS input injected)."
        else:
            summary, verified, action_ok = await self._execute_browser_or_desktop(cmd)

        if not action_ok:
            self.last_error = summary
        self.last_summary = summary
        self.history.append(
            GhostyHistoryEntry(
                ts=time.time(),
                instruction=instruction,
                command=cmd.raw,
                summary=summary,
                mode=self.mode,
            )
        )
        await self.memory.store.record_audit_log(
            action_type=f"ghosty_{cmd.verb}",
            target=cmd.raw,
            command=[cmd.verb],
            ok=action_ok,
            detail=summary,
        )
        return GhostyStepResult(
            ok=action_ok,
            state=self.state,
            mode=self.mode,
            summary=summary,
            command=cmd.raw,
            safety=verdict,
            frame_seq=frame_seq,
            verified=verified,
            error=None if action_ok else summary,
            speech_text=narrate_action(
                verb=cmd.verb,
                args=cmd.args,
                mode=self.mode,
                state=self.state,
                fallback_text=summary,
            ),
            epistemic_status=EpistemicStatus.OBSERVED,
        )

    def _launch_metrolist(self) -> tuple[str, bool]:
        """Launch Metrolist via explicit launch command, PATH, or .desktop entry (no shell=True)."""
        import shlex
        import subprocess

        from ghostclaw.execution.app_controller import AppController

        if self.metrolist_launch_cmd:
            try:
                argv = shlex.split(self.metrolist_launch_cmd)
                subprocess.Popen(
                    argv,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                self._metrolist_launched_at = time.monotonic()
                return "Launched Metrolist.", True
            except (OSError, ValueError) as exc:
                return f"Could not launch Metrolist: {exc}", False

        try:
            res = AppController().open_app("metrolist")
            self._metrolist_launched_at = time.monotonic()
            return res.message, res.ok
        except (PermissionError, FileNotFoundError, ValueError) as exc:
            return (
                f"Could not launch Metrolist automatically ({exc}). "
                "Set GHOSTCLAW_METROLIST_LAUNCH_CMD in .env to its executable path.",
                False,
            )

    async def _execute_browser_or_desktop(self, cmd: GhostyCommand) -> tuple[str, bool, bool]:
        """Route music MCP, browser-native Playwright, or desktop OS actions."""
        if cmd.verb == "open" and str(cmd.args.get("target", "")).strip().lower() == "metrolist":
            msg, ok = self._launch_metrolist()
            return msg, ok, ok

        if cmd.verb == "close_app":
            from ghostclaw.platform import get_platform_controller

            app_name = str(cmd.args.get("target", "")).strip()
            res = get_platform_controller().close_app(app_name)
            return res.message, res.ok, res.ok

        if cmd.verb in {
            "minimize_window",
            "maximize_window",
            "restore_window",
            "focus_window",
        }:
            from ghostclaw.platform import get_platform_controller

            target = str(cmd.args.get("target", "")).strip()
            ctrl = get_platform_controller()
            if cmd.verb == "minimize_window":
                wres = ctrl.minimize_window(target)
            elif cmd.verb == "maximize_window":
                wres = ctrl.maximize_window(target)
            elif cmd.verb == "restore_window":
                wres = ctrl.restore_window(target)
            else:
                wres = ctrl.focus_window(target)
            return wres.message, wres.ok, wres.ok

        if cmd.verb.startswith("music_"):
            action_map = {
                "music_play": "play",
                "music_playlist": "playlist",
                "music_playlists": "playlists",
                "music_pause": "pause",
                "music_resume": "resume",
                "music_next": "next",
                "music_prev": "previous",
                "music_stop": "stop",
                "music_status": "status",
            }
            query = str(cmd.args.get("query", "")).strip() or None
            if (
                self._metrolist_launched_at > 0
                and (time.monotonic() - self._metrolist_launched_at) < 15.0
            ):
                await self.metrolist.wait_until_ready(timeout_s=8.0)
                self._metrolist_launched_at = 0.0
            mres = await self.metrolist.run_action(action_map[cmd.verb], query=query)
            return mres.summary, mres.ok, mres.ok

        browser_verbs = {
            "open_tab",
            "list_tabs",
            "switch_tab",
            "close_tab",
            "close_all_tabs",
            "navigate",
            "search_google",
            "search_youtube",
            "open_video",
            "find_text",
            "back",
            "forward",
        }
        target_str = str(cmd.args.get("target", "")).strip()
        is_browser_open = cmd.verb == "open" and (
            target_str.startswith(("http://", "https://"))
            or target_str.lower() in {"youtube", "chrome", "chromium", "firefox"}
        )

        if cmd.verb in browser_verbs or is_browser_open or (
            self.browser.is_connected and cmd.verb in {"scroll", "click", "type"}
        ):
            try:
                if cmd.verb == "open_tab":
                    res = await self.browser.new_tab()
                    return res.summary, res.verified, res.ok
                if cmd.verb == "list_tabs":
                    res = await self.browser.list_tabs()
                    return res.summary, res.verified, res.ok
                if cmd.verb == "switch_tab":
                    idx = int(cmd.args.get("index", 1))  # type: ignore[arg-type]
                    res = await self.browser.switch_tab(idx)
                    return res.summary, res.verified, res.ok
                if cmd.verb == "close_tab":
                    res = await self.browser.close_tab()
                    return res.summary, res.verified, res.ok
                if cmd.verb == "close_all_tabs":
                    res = await self.browser.close_all_tabs()
                    return res.summary, res.verified, res.ok
                if cmd.verb == "navigate":
                    res = await self.browser.navigate(str(cmd.args.get("url", "")))
                    return res.summary, res.verified, res.ok
                if cmd.verb == "search_google":
                    if cmd.args.get("new_tab"):
                        await self.browser.new_tab()
                    res = await self.browser.search_google(str(cmd.args.get("query", "")))
                    return res.summary, res.verified, res.ok
                if cmd.verb == "search_youtube":
                    res = await self.browser.search_youtube(str(cmd.args.get("query", "")))
                    return res.summary, res.verified, res.ok
                if cmd.verb == "open_video":
                    res = await self.browser.open_youtube_video(str(cmd.args.get("title", "")))
                    return res.summary, res.verified, res.ok
                if cmd.verb == "find_text":
                    res = await self.browser.find_on_page(str(cmd.args.get("query", "")))
                    return res.summary, res.verified, res.ok
                if cmd.verb == "back":
                    res = await self.browser.go_back()
                    return res.summary, res.verified, res.ok
                if cmd.verb == "forward":
                    res = await self.browser.go_forward()
                    return res.summary, res.verified, res.ok
                if is_browser_open and target_str.startswith(("http://", "https://")):
                    res = await self.browser.navigate(target_str)
                    return res.summary, res.verified, res.ok
                if self.browser.is_connected and cmd.verb == "scroll":
                    dy = int(cmd.args.get("dy", 0))  # type: ignore[arg-type]
                    res = await self.browser.scroll("up" if dy > 0 else "down")
                    return res.summary, res.verified, res.ok
                if self.browser.is_connected and cmd.verb == "type":
                    hint = str(cmd.args.get("target_hint", ""))
                    res = await self.browser.type_into(hint, str(cmd.args.get("text", "")))
                    return res.summary, res.verified, res.ok
                if (
                    self.browser.is_connected
                    and cmd.verb == "click"
                    and cmd.args.get("target_name")
                ):
                    res = await self.browser.click_element(str(cmd.args["target_name"]))
                    return res.summary, res.verified, res.ok
            except BrowserUnavailableError:
                # Honest fallback to xdg-open for search/URLs when no CDP/Playwright binary exists
                if cmd.verb == "navigate":
                    url = str(cmd.args.get("url", ""))
                    out = execute_linux_command(
                        GhostyCommand("open", {"target": url}, url), self.last_snapshot
                    )
                    return out.message, False, out.ok
                if cmd.verb == "search_google":
                    q = quote_plus(str(cmd.args.get("query", "")))
                    url = f"https://www.google.com/search?q={q}"
                    out = execute_linux_command(
                        GhostyCommand("open", {"target": url}, url), self.last_snapshot
                    )
                    return out.message, False, out.ok
                if cmd.verb == "search_youtube":
                    q = quote_plus(str(cmd.args.get("query", "")))
                    url = f"https://www.youtube.com/results?search_query={q}"
                    out = execute_linux_command(
                        GhostyCommand("open", {"target": url}, url), self.last_snapshot
                    )
                    return out.message, False, out.ok
                if cmd.verb == "open_tab":
                    out = execute_linux_command(
                        GhostyCommand("press", {"combo": "ctrl+t"}, "press ctrl+t"),
                        self.last_snapshot,
                    )
                    return out.message, False, out.ok
                if cmd.verb == "back":
                    out = execute_linux_command(
                        GhostyCommand("press", {"combo": "alt+left"}, "press alt+left"),
                        self.last_snapshot,
                    )
                    return out.message, False, out.ok

        outcome = execute_linux_command(cmd, self.last_snapshot)
        return outcome.message, outcome.ok, outcome.ok


