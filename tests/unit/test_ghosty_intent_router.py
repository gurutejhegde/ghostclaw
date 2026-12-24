"""Dedicated intent-routing evaluation dataset and regression tests for Ghosty."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from ghostclaw.agents.execution_agent import ExecutionAgent
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.ghosty.browser import BrowserController, BrowserPageContext, YouTubeVideoItem
from ghostclaw.ghosty.commands import match_instant_command
from ghostclaw.ghosty.intent import ContextLevel, HybridIntentRouter
from ghostclaw.ghosty.service import GhostySessionService
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore

# (input, expected_route, expected_intent, needs_clarify, has_active_tabs, has_video_ctx)
ROUTING_DATASET: list[tuple[str, str, str, bool, bool, bool]] = [
    # 1. Simple commands (FAST PATH, no LLM)
    ("Open a tab.", "fast", "browser.new_tab", False, False, False),
    ("Open a new tab", "fast", "browser.new_tab", False, False, False),
    ("Open YouTube", "fast", "browser.navigate", False, False, False),
    ("Scroll down", "fast", "browser.scroll_down", False, False, False),
    ("Pause music", "fast", "music.pause", False, False, False),
    ("Increase volume", "fast", "media.volume_up", False, False, False),
    ("Go back", "fast", "browser.back", False, False, False),
    ("Search Google for antigravity", "fast", "browser.search_google", False, False, False),
    # 2. Compound commands (LLM PATH, never hijacked by _OPEN_CMD)
    (
        "Open browser and then open YouTube in there and in YouTube search Python.",
        "llm",
        "workflow.compound",
        False,
        False,
        False,
    ),
    (
        "Open YouTube, search for Python tutorials, and play the first result.",
        "llm",
        "workflow.compound",
        False,
        False,
        False,
    ),
    (
        "Open Chrome and search for FastAPI docs",
        "llm",
        "workflow.compound",
        False,
        False,
        False,
    ),
    # 3. Ambiguous commands (CLARIFY PATH)
    ("do it", "clarify", "ambiguous.clarify", True, False, False),
    ("open the other one", "clarify", "ambiguous.clarify", True, False, False),
    ("", "clarify", "unknown.empty", True, False, False),
    # 4. Context-dependent commands
    ("Play that video.", "clarify", "browser.play_referenced_video", True, False, False),
    ("Play that video.", "llm", "contextual.resolve", False, False, True),
    ("Open the other tab.", "fast", "browser.switch_other_tab", False, True, False),
    ("Open the other tab.", "llm", "contextual.resolve", False, False, False),
    (
        "Open the document I downloaded yesterday",
        "llm",
        "contextual.resolve",
        False,
        False,
        False,
    ),
    # 5. Voice transcription variations
    ("hey ghosty, open a tab please!", "fast", "browser.new_tab", False, False, False),
    ("Could you please pause music", "fast", "music.pause", False, False, False),
    # 6. Commands with "find", "play", "search", "open"
    ("Find a video from Bro Code.", "llm", "browser.find_and_play_video", False, False, False),
    ("Search YouTube for Python tutorials", "fast", "browser.search_youtube", False, False, False),
    (
        "Find something useful for my current project",
        "llm",
        "contextual.resolve",
        False,
        False,
        False,
    ),
    # 7. Invalid / unknown multi-word targets (must NOT become open_target!)
    ("Open something random that does not exist", "llm", "semantic.plan", False, False, False),
    # 8. Potentially destructive / irreversible commands (CLARIFY, high risk)
    ("Delete the old project.", "clarify", "safety.confirm_destructive", True, False, False),
    ("Send it to him.", "clarify", "safety.confirm_destructive", True, False, False),
]


@pytest.mark.parametrize(
    "text,expected_route,expected_intent,needs_clarify,has_tabs,has_video",
    ROUTING_DATASET,
)
def test_hybrid_intent_routing_dataset(
    text: str,
    expected_route: str,
    expected_intent: str,
    needs_clarify: bool,
    has_tabs: bool,
    has_video: bool,
) -> None:
    router = HybridIntentRouter()
    decision = router.route(
        text,
        has_active_tabs=has_tabs,
        has_last_video_context=has_video,
    )
    assert decision.selected.route == expected_route
    assert decision.selected.intent == expected_intent
    assert decision.selected.requires_clarification is needs_clarify
    assert decision.llm_required is (expected_route == "llm")
    if expected_route == "fast":
        assert decision.latency_ms < 5.0


def test_open_a_tab_candidate_ranking() -> None:
    router = HybridIntentRouter()
    decision = router.route("Open a tab")
    intents = [c.intent for c in decision.candidates]
    assert "browser.new_tab" in intents
    assert "application.open" in intents
    assert decision.selected.intent == "browser.new_tab"
    assert decision.selected.route == "fast"
    assert decision.llm_required is False
    assert decision.selected.context_level == ContextLevel.L0_SESSION


def test_greedy_open_regex_never_hijacks_unknown_phrases() -> None:
    assert match_instant_command("open a tab") is not None
    assert match_instant_command("open a tab").verb == "open_tab"  # type: ignore[union-attr]
    assert (
        match_instant_command(
            "open browser and then open youtube in there and in youtube search python"
        )
        is None
    )
    assert match_instant_command("open the document I downloaded yesterday") is None


@pytest.mark.asyncio
async def test_service_routes_compound_to_llm_and_fast_skips_llm(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "router_svc.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        llm = MockLLMClient(
            responder=lambda _p, _s: json.dumps({
                "steps": [
                    "open_tab",
                    "navigate https://www.youtube.com",
                    'search_youtube "python"',
                ],
                "say": "Opening YouTube and searching Python.",
                "clarify": "",
                "needs_vision": False,
            })
        )
        exec_agent = ExecutionAgent(llm=llm, memory=mem)
        svc = GhostySessionService(memory=mem, execution=exec_agent, llm=llm)
        await svc.start(mode="dry_run")

        # Fast path: zero LLM calls
        r_fast = await svc.step("Open a tab.")
        assert r_fast.ok
        assert svc.last_route is not None
        assert svc.last_route.selected.route == "fast"
        assert svc.last_route.selected.intent == "browser.new_tab"
        assert len(llm.calls) == 0

        # Compound path: invokes LLM planner and executes sequential steps
        r_comp = await svc.step(
            "Open browser and then open YouTube in there and in YouTube search Python."
        )
        assert r_comp.ok
        assert svc.last_route is not None
        assert svc.last_route.selected.route == "llm"
        assert len(llm.calls) == 1
        assert "open_tab" in r_comp.summary
        assert "search_youtube" in r_comp.summary

        # Destructive path: clarifies without calling LLM or executing
        r_del = await svc.step("Delete the old project.")
        assert not r_del.ok
        assert r_del.needs_clarification is True
        assert svc.last_route.selected.risk == "high"
        assert len(llm.calls) == 1
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_youtube_video_matches_creator_with_filler_words() -> None:
    ctrl = BrowserController()
    fake_page = AsyncMock()
    fake_page.url = "https://www.youtube.com/watch?v=abc123"
    fake_page.title = AsyncMock(return_value="Python Full Course - Bro Code - YouTube")
    fake_page.goto = AsyncMock()
    fake_page.is_closed = lambda: False

    ctrl._page = fake_page
    ctrl.get_page_context = AsyncMock(  # type: ignore[method-assign]
        return_value=BrowserPageContext(
            url="https://www.youtube.com/results?search_query=python",
            title="python - YouTube",
            youtube_videos=[
                YouTubeVideoItem(
                    index=1,
                    title="Python Full Course for Beginners - Bro Code",
                    href="/watch?v=abc123",
                ),
                YouTubeVideoItem(
                    index=2,
                    title="Learn Python in 1 Hour",
                    href="/watch?v=def456",
                ),
            ],
            backend="cdp",
        )
    )

    res = await ctrl.open_youtube_video("from bro code")
    assert res.ok is True
    assert res.verified is True
    assert "Bro Code" in res.summary


def test_youtube_context_memory_and_pronoun_search_resolution() -> None:
    router = HybridIntentRouter()

    # 1. Trailing '?' stripped + active site YouTube routes "search for Dune Trailer?" to YouTube
    d1 = router.route("Can you please search for Dune Trailer?", active_site="youtube")
    assert d1.selected.route == "fast"
    assert d1.selected.intent == "browser.search_youtube"
    assert d1.selected.parameters["query"] == "Dune Trailer"

    # 2. "search it in the YouTube?" resolves "it" from last_search_query
    d2 = router.route(
        "Can you please search it in the YouTube?",
        last_search_query="Dune Trailer",
    )
    assert d2.selected.route == "fast"
    assert d2.selected.intent == "browser.search_youtube"
    assert d2.selected.parameters["query"] == "Dune Trailer"

    # 3. "search the dual trailer in the YouTube." strips "in the YouTube" cleanly
    d3 = router.route("Can you please search the dual trailer in the YouTube.")
    assert d3.selected.route == "fast"
    assert d3.selected.intent == "browser.search_youtube"
    assert d3.selected.parameters["query"] == "the dual trailer"

    # 4. Without last_search_query, "search it in the YouTube?" does NOT search Google literally
    d4 = router.route("Can you please search it in the YouTube?")
    assert d4.selected.intent != "browser.search_google"
