"""Unit tests for Ghosty V1 browser automation, OCR perception, and acceptance workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from PIL import Image

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.ghosty.browser import BrowserActionResult, BrowserPageContext, detect_browsers
from ghostclaw.ghosty.perception import extract_ocr_data
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore


class _FakeBrowserController:
    """In-memory browser controller verifying Ghosty V1 workflow routing."""

    def __init__(self) -> None:
        self.attached_via = "cdp"
        self.is_connected = True
        self.history: list[str] = ["https://example.com"]
        self.calls: list[str] = []

    async def get_page_context(self) -> BrowserPageContext:
        return BrowserPageContext(url=self.history[-1], title="Fake Page", backend="cdp")

    async def new_tab(self, url: str = "about:blank") -> BrowserActionResult:
        self.calls.append("new_tab")
        return BrowserActionResult(
            ok=True, verified=True, action="new_tab", summary="Opened a new browser tab.", url=url
        )

    async def navigate(self, url: str) -> BrowserActionResult:
        self.calls.append(f"navigate:{url}")
        self.history.append(url)
        return BrowserActionResult(
            ok=True, verified=True, action="navigate", summary=f"Opened {url}.", url=url
        )

    async def search_google(self, query: str) -> BrowserActionResult:
        self.calls.append(f"search_google:{query}")
        self.history.append(f"https://www.google.com/search?q={query}")
        return BrowserActionResult(
            ok=True,
            verified=True,
            action="search_google",
            summary=f"Searched Google for {query}.",
            url=self.history[-1],
        )

    async def search_youtube(self, query: str) -> BrowserActionResult:
        self.calls.append(f"search_youtube:{query}")
        self.history.append(f"https://www.youtube.com/results?search_query={query}")
        return BrowserActionResult(
            ok=True,
            verified=True,
            action="search_youtube",
            summary=f"Found 5 YouTube results for {query}.",
            url=self.history[-1],
        )

    async def open_youtube_video(self, title_query: str) -> BrowserActionResult:
        self.calls.append(f"open_video:{title_query}")
        self.history.append("https://www.youtube.com/watch?v=demo123")
        return BrowserActionResult(
            ok=True,
            verified=True,
            action="open_youtube_video",
            summary=f"Opened video: {title_query}.",
            url=self.history[-1],
        )

    async def find_on_page(self, query: str) -> BrowserActionResult:
        self.calls.append(f"find:{query}")
        return BrowserActionResult(
            ok=True,
            verified=True,
            action="find_on_page",
            summary=f'Found 2 match(es) for "{query}" on this page.',
        )

    async def scroll(
        self, direction: Literal["up", "down"] = "down", pixels: int = 520
    ) -> BrowserActionResult:
        self.calls.append(f"scroll:{direction}")
        return BrowserActionResult(
            ok=True, verified=True, action="scroll", summary=f"Scrolled {direction}."
        )

    async def go_back(self) -> BrowserActionResult:
        self.calls.append("back")
        if len(self.history) > 1:
            self.history.pop()
        return BrowserActionResult(
            ok=True, verified=True, action="go_back", summary="Went back to the previous page."
        )

    async def go_forward(self) -> BrowserActionResult:
        self.calls.append("forward")
        return BrowserActionResult(
            ok=True, verified=True, action="go_forward", summary="Went forward."
        )


def test_detect_browsers_and_ocr_data(monkeypatch) -> None:
    disc = detect_browsers(cdp_url="http://127.0.0.1:19222")
    assert isinstance(disc.installed, list)
    assert disc.cdp_available is False

    monkeypatch.setattr(
        "shutil.which",
        lambda name: "/usr/bin/tesseract" if name == "tesseract" else None,
    )

    class _FakeTesseract:
        class Output:
            DICT = "dict"

        @staticmethod
        def image_to_data(_img, output_type=None):
            return {
                "text": ["Search", "YouTube", ""],
                "left": [10, 80, 0],
                "top": [20, 20, 0],
                "width": [50, 60, 0],
                "height": [18, 18, 0],
                "conf": ["95", "92", "-1"],
            }

    monkeypatch.setitem(__import__("sys").modules, "pytesseract", _FakeTesseract)
    text, words = extract_ocr_data(Image.new("RGB", (200, 100)))
    assert text == "Search YouTube"
    assert len(words) == 2
    assert words[0].confidence == 95.0


@pytest.mark.asyncio
async def test_ghosty_v1_acceptance_checklist_workflows(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "v1.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=memory)
        fake_browser = _FakeBrowserController()
        orch.ghosty.browser = fake_browser  # type: ignore[assignment]
        await orch.ghosty.start(mode="live", project_id="proj_v1")

        # 1. Open new browser tab
        r1 = await orch.handle_user_message("Ghosty, open a new browser tab.")
        assert "new browser tab" in r1.reply.lower()

        # 2. Search Google
        r2 = await orch.handle_user_message("Search Google for FastAPI tutorials.")
        assert "google" in r2.reply.lower()

        # 3. Open YouTube
        r3 = await orch.handle_user_message("Open YouTube.")
        assert "youtube" in r3.reply.lower()

        # 4. Search YouTube
        r4 = await orch.handle_user_message("Search YouTube for Python agent tutorials.")
        assert "youtube" in r4.reply.lower()

        # 5. Open video by title
        r5 = await orch.handle_user_message("Open the video titled Python Agent Tutorial.")
        assert "Python Agent Tutorial" in r5.reply

        # 6. Scroll down
        r6 = await orch.handle_user_message("Scroll down.")
        assert "scrolled down" in r6.reply.lower()

        # 7. Find text on page
        r7 = await orch.handle_user_message("Find FastAPI on this page.")
        assert "FastAPI" in r7.reply

        # 8. Compound: Go back and open a new tab
        r8 = await orch.handle_user_message("Go back and open a new tab.")
        assert "new browser tab" in r8.reply.lower()
        assert "back" in fake_browser.calls

        # 9. Pause & resume preserves remaining steps
        orch.ghosty.remaining_steps = ["scroll down"]
        orch.ghosty.pause()
        assert orch.ghosty.state == "paused"
        resumed = await orch.ghosty.resume()
        assert resumed.ok is True
        assert resumed.verified is True
        assert orch.ghosty.remaining_steps == []

        # 10. Immediate stop cancels pending steps
        orch.ghosty.remaining_steps = ["open youtube"]
        stopped = orch.ghosty.stop()
        assert stopped.state == "stopped"
        assert orch.ghosty.remaining_steps == []
    finally:
        await store.close()


def test_detect_human_gate() -> None:
    from ghostclaw.ghosty.browser import detect_human_gate

    assert detect_human_gate("https://example.com", "Docs", "Welcome") is None
    assert (
        detect_human_gate(
            "https://example.com/login", "Just a moment...", "Verify you are human"
        )
        is not None
    )
    assert detect_human_gate("https://example.com", "2-Step Verification", "") is not None


@pytest.mark.asyncio
async def test_ghosty_pauses_on_human_gate_and_routes_tabs(tmp_path: Path) -> None:
    class _TabAndGateBrowser(_FakeBrowserController):
        def __init__(self) -> None:
            super().__init__()
            self.gate: str | None = None

        async def get_page_context(self) -> BrowserPageContext:
            return BrowserPageContext(
                url=self.history[-1],
                title="Tab Page",
                backend="cdp",
                human_gate=self.gate,
            )

        async def list_tabs(self) -> BrowserActionResult:
            self.calls.append("list_tabs")
            return BrowserActionResult(
                ok=True, verified=True, action="list_tabs", summary="Open tabs: 1*. Tab Page"
            )

        async def switch_tab(self, index: int) -> BrowserActionResult:
            self.calls.append(f"switch_tab:{index}")
            return BrowserActionResult(
                ok=True, verified=True, action="switch_tab", summary=f"Switched to tab {index}."
            )

        async def close_tab(self) -> BrowserActionResult:
            self.calls.append("close_tab")
            return BrowserActionResult(
                ok=True, verified=True, action="close_tab", summary="Closed tab (1 remaining)."
            )

    store = IntentionGraphStore(tmp_path / "gate.db")
    await store.initialize()
    try:
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=MemoryAgent(store))
        b = _TabAndGateBrowser()
        orch.ghosty.browser = b  # type: ignore[assignment]
        await orch.ghosty.start(mode="live")

        r_list = await orch.ghosty.step("list_tabs")
        assert r_list.ok and "Open tabs" in r_list.summary
        r_sw = await orch.ghosty.step("switch_tab 2")
        assert r_sw.ok and "tab 2" in r_sw.summary
        r_cl = await orch.ghosty.step("close_tab")
        assert r_cl.ok and "Closed tab" in r_cl.summary

        # Human gate pauses immediately without executing further actions
        b.gate = "CAPTCHA verification"
        r_gate = await orch.ghosty.step("scroll down")
        assert r_gate.ok is False
        assert r_gate.state == "paused"
        assert "CAPTCHA" in r_gate.summary
    finally:
        await store.close()
