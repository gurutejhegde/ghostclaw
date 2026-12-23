"""Unit tests for Ghosty's structured multi-step TaskPlanner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.ghosty.browser import BrowserActionResult, BrowserPageContext
from ghostclaw.ghosty.commands import parse_command_line
from ghostclaw.ghosty.perception import DisplayInfo, ScreenContext, UIElement
from ghostclaw.ghosty.planner import MAX_PLAN_STEPS, TaskPlanner, build_planner_prompt
from ghostclaw.memory.graph_store import IntentionGraphStore


class _StubJsonLLM:
    """Minimal LLM stub returning a preconfigured JSON payload."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.prompts: list[str] = []

    async def complete_json(self, prompt: str, *, system: str = "") -> dict[str, Any]:
        self.prompts.append(prompt)
        return self.payload


class _FakeBrowser:
    def __init__(self) -> None:
        self.is_connected = True
        self.attached_via = "cdp"
        self.calls: list[str] = []

    async def get_page_context(self) -> BrowserPageContext:
        return BrowserPageContext(
            url="https://www.youtube.com/results?search_query=python",
            title="python - YouTube",
            backend="cdp",
        )

    async def search_youtube(self, query: str) -> BrowserActionResult:
        self.calls.append(f"search_youtube:{query}")
        return BrowserActionResult(
            ok=True, verified=True, action="search_youtube", summary=f"Searched YouTube: {query}"
        )

    async def open_youtube_video(self, title_query: str) -> BrowserActionResult:
        self.calls.append(f"open_video:{title_query}")
        return BrowserActionResult(
            ok=True, verified=True, action="open_youtube_video", summary=f"Opened {title_query}"
        )


def test_build_planner_prompt_includes_dom_youtube_atspi() -> None:
    ctx = ScreenContext(
        active_app="Chrome",
        active_window="YouTube",
        display=DisplayInfo(width=1920, height=1080, scale=1.5, backend="cosmic-randr"),
        elements=[UIElement(index=0, role="button", name="Search")],
        browser_url="https://www.youtube.com/results?search_query=fastapi",
        browser_title="fastapi - YouTube",
        browser_elements=["[0] link 'Home'", "[1] textbox 'Search'"],
        youtube_videos=["[0] FastAPI Full Course"],
        ocr_text="should be skipped when DOM present",
        browser_backend="cdp",
    )
    prompt = build_planner_prompt(
        "play the first video",
        mode="live",
        context=ctx,
        recent_actions=["search_youtube \"fastapi\""],
    )
    assert "https://www.youtube.com/results?search_query=fastapi" in prompt
    assert "[1] textbox 'Search'" in prompt
    assert "[0] FastAPI Full Course" in prompt
    assert "AT-SPI elements: [0] button 'Search'" in prompt
    assert "should be skipped when DOM present" not in prompt

    # Without DOM elements, OCR fallback text IS included.
    ctx_no_dom = ScreenContext(display=ctx.display, ocr_text="Calculator 42")
    prompt_ocr = build_planner_prompt(
        "read result", mode="dry_run", context=ctx_no_dom, recent_actions=[]
    )
    assert "OCR visible text: Calculator 42" in prompt_ocr


def test_parse_tab_commands() -> None:
    assert parse_command_line("list_tabs") is not None
    cmd = parse_command_line("switch_tab 2")
    assert cmd is not None and cmd.verb == "switch_tab" and cmd.args["index"] == 2
    assert parse_command_line("close_tab") is not None


@pytest.mark.asyncio
async def test_task_planner_multistep_legacy_and_clarify() -> None:
    ctx = ScreenContext(display=DisplayInfo())

    # Multi-step capped at MAX_PLAN_STEPS
    llm = _StubJsonLLM(
        {
            "steps": [f'search_google "q{i}"' for i in range(MAX_PLAN_STEPS + 3)],
            "say": "Running searches.",
        }
    )
    planner = TaskPlanner(llm=llm)  # type: ignore[arg-type]
    plan = await planner.plan("search lots", mode="dry_run", context=ctx)
    assert len(plan.steps) == MAX_PLAN_STEPS
    assert plan.say == "Running searches."

    # Legacy single command key
    legacy = TaskPlanner(
        llm=_StubJsonLLM({"command": 'navigate "https://example.com"', "say": "Opening."})  # type: ignore[arg-type]
    )
    plan_legacy = await legacy.plan("go to example", mode="live", context=ctx)
    assert len(plan_legacy.steps) == 1
    assert plan_legacy.steps[0].parsed.verb == "navigate"

    # Ambiguous request asks for clarification
    ambig = TaskPlanner(
        llm=_StubJsonLLM(
            {"steps": [], "clarify": "Which video should I open?", "needs_vision": True}
        )  # type: ignore[arg-type]
    )
    plan_ambig = await ambig.plan("do it", mode="live", context=ctx)
    assert plan_ambig.steps == []
    assert plan_ambig.clarify == "Which video should I open?"
    assert plan_ambig.needs_vision is True


@pytest.mark.asyncio
async def test_service_executes_multistep_plan_from_task_planner(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "ghosty_planner.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        llm = _StubJsonLLM(
            {
                "steps": ['search_youtube "python agents"', 'open_video "first"'],
                "say": "Searching and opening the first video.",
            }
        )
        orch = CentralOrchestrator(llm=llm, memory=memory)  # type: ignore[arg-type]
        fake_browser = _FakeBrowser()
        orch.ghosty.browser = fake_browser  # type: ignore[assignment]

        res = await orch.ghosty.step(
            "look up python agents on yt and play the top one", mode="live"
        )
        assert res.ok is True
        assert fake_browser.calls == ["search_youtube:python agents", "open_video:first"]
        assert "Searched YouTube: python agents" in res.summary
        assert "Opened first" in res.summary
    finally:
        await store.close()
