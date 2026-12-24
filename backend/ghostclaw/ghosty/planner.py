"""Structured multi-step natural-language planner for Ghosty."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ghostclaw.ghosty.commands import GhostyCommand, parse_command_line

if TYPE_CHECKING:
    from ghostclaw.ghosty.perception import ScreenContext
    from ghostclaw.llm.base import LLMClient

MAX_PLAN_STEPS = 6

GHOSTY_PLANNER_SYSTEM = """You are Ghosty, GhostClaw's browser & desktop action planner on Linux.
Convert the user's request into a SHORT ordered list of safe command steps (1 to 6 steps),
or ask ONE concise clarifying question if the request is genuinely too vague to act on.

Available browser commands (preferred when working in a browser):
- open_tab
- navigate "https://..."
- search_google "query"
- search_youtube "query"
- open_video "title or first"
- find_text "text on page"
- back
- forward
- list_tabs
- switch_tab 1
- close_tab
- close_all_tabs

Available music commands (Metrolist MCP):
- music_play "song or artist"
- music_pause
- music_resume
- music_next
- music_prev
- music_stop
- music_status

Available interaction & desktop commands:
- open "chrome" | "firefox" | "calculator" | "code" | "nautilus" | "vlc" | "obsidian" | "metrolist"
- close_app "chrome" | "firefox" | "calculator" | "code" | "nautilus" | "vlc" | "metrolist"
- minimize_window "window or app"
- maximize_window "window or app"
- restore_window "window or app"
- focus_window "window or app"
- click "Button or link label"
- type "text to type"
- press ctrl+t | ctrl+w | ctrl+tab | ctrl+shift+tab | ctrl+r | alt+left | alt+right | Return
- scroll 640 360 0 -480   (negative dy = down, positive dy = up)

Rules:
- Never invent URLs for specific videos; use `search_youtube` then `open_video`.
- For compound workflows (e.g. "open browser, go to youtube, search python"), output ordered
  dependent steps directly (e.g. `["open_tab", "navigate https://www.youtube.com",
  "search_youtube \"python\""]`).
- For "find a video from X", first `search_youtube "X"` if not on results, then `open_video "X"`.
- Resolve contextual refs ("that video", "the other tab", "second one") from provided context.
- If the request is ambiguous (e.g. "do it" with no context), leave `steps` empty and set `clarify`.
- If no OS/browser action is needed (pure question), leave `steps` empty and answer in `say`.
- Set `needs_vision` to true only if DOM, AT-SPI, and OCR context are all missing/insufficient.

Respond ONLY with JSON:
{
  "steps": ["step 1", "step 2"],
  "say": "<short natural 1-sentence reply>",
  "clarify": "<short question ONLY if genuinely ambiguous, else empty string>",
  "needs_vision": false
}"""


@dataclass(frozen=True)
class PlannedStep:
    """Single validated command step in an ActionPlan."""

    command: str
    parsed: GhostyCommand


@dataclass
class ActionPlan:
    """Structured multi-step plan produced by TaskPlanner."""

    steps: list[PlannedStep] = field(default_factory=list)
    say: str | None = None
    clarify: str | None = None
    needs_vision: bool = False


def build_planner_prompt(
    instruction: str,
    *,
    mode: str,
    context: ScreenContext,
    recent_actions: list[str],
) -> str:
    """Build a structured text prompt containing real browser DOM, AT-SPI, and OCR context."""
    parts = [f"Current mode: {mode}"]

    if context.browser_url or context.browser_title:
        parts.append(
            f"Active browser tab ({context.browser_backend}): "
            f"{context.browser_title or '(untitled)'} — {context.browser_url}"
        )
    if context.browser_elements:
        parts.append("Browser DOM elements:\n" + "\n".join(context.browser_elements[:20]))
    if context.youtube_videos:
        parts.append("YouTube search results:\n" + "\n".join(context.youtube_videos[:10]))

    if context.active_app or context.active_window:
        parts.append(
            f"Active OS window: {context.active_app or 'unknown'} / "
            f"{context.active_window or 'unknown'}"
        )
    if context.elements:
        atspi = ", ".join(f"[{e.index}] {e.role} '{e.name}'" for e in context.elements[:15])
        parts.append(f"AT-SPI elements: {atspi}")

    if context.ocr_text and not context.browser_elements:
        parts.append(f"OCR visible text: {context.ocr_text[:600]}")

    parts.append(f"Recent actions: {', '.join(recent_actions[-4:]) if recent_actions else 'none'}")
    parts.append(f"User request: {instruction}")
    return "\n\n".join(parts)


class TaskPlanner:
    """Translates natural-language instructions + ScreenContext into an ordered ActionPlan."""

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm

    async def plan(
        self,
        instruction: str,
        *,
        mode: str,
        context: ScreenContext,
        recent_actions: list[str] | None = None,
    ) -> ActionPlan:
        """Call the configured LLM and parse a validated ActionPlan."""
        if self.llm is None:
            return ActionPlan()

        from ghostclaw.llm.base import LLMProviderError

        prompt = build_planner_prompt(
            instruction,
            mode=mode,
            context=context,
            recent_actions=recent_actions or [],
        )
        try:
            data = await self.llm.complete_json(prompt, system=GHOSTY_PLANNER_SYSTEM)
        except LLMProviderError:
            return ActionPlan()

        raw_steps: list[str] = []
        if isinstance(data.get("steps"), list):
            raw_steps = [str(s).strip() for s in data["steps"] if str(s).strip()]
        elif data.get("command"):
            # Backward compatibility with single-command JSON payloads
            cmd_str = str(data["command"]).strip()
            if cmd_str:
                raw_steps = [cmd_str]

        planned: list[PlannedStep] = []
        for raw in raw_steps[:MAX_PLAN_STEPS]:
            parsed = parse_command_line(raw)
            if parsed is not None:
                planned.append(PlannedStep(command=parsed.raw, parsed=parsed))

        say_text = str(data.get("say", "") or "").strip() or None
        clarify_text = str(data.get("clarify", "") or "").strip() or None
        needs_vision = bool(data.get("needs_vision", False))
        return ActionPlan(
            steps=planned,
            say=say_text,
            clarify=clarify_text,
            needs_vision=needs_vision,
        )
