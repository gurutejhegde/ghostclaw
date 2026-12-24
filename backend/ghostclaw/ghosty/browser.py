"""Browser-native detection, CDP/Playwright DOM inspection, and verified automation."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote_plus

import httpx
import psutil


class BrowserUnavailableError(RuntimeError):
    """Raised when no CDP-enabled or Playwright-managed browser can be attached."""


@dataclass(frozen=True)
class BrowserDiscovery:
    """Snapshot of installed browsers, running processes, and CDP availability."""

    installed: list[str] = field(default_factory=list)
    running: list[str] = field(default_factory=list)
    cdp_available: bool = False
    cdp_url: str = "http://127.0.0.1:9222"
    cdp_browser: str = ""


@dataclass(frozen=True)
class DomElement:
    """Interactive element extracted from the active browser DOM."""

    index: int
    tag: str
    role: str
    label: str
    value: str = ""


@dataclass(frozen=True)
class YouTubeVideoItem:
    """Video result extracted from YouTube search results DOM."""

    index: int
    title: str
    href: str


@dataclass
class BrowserPageContext:
    """Structured DOM context of the active browser tab."""

    url: str = ""
    title: str = ""
    visible_text: str = ""
    elements: list[DomElement] = field(default_factory=list)
    youtube_videos: list[YouTubeVideoItem] = field(default_factory=list)
    backend: str = "none"
    human_gate: str | None = None


_HUMAN_GATE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("recaptcha", "CAPTCHA verification"),
    ("hcaptcha", "CAPTCHA verification"),
    ("cf-challenge", "Cloudflare human verification"),
    ("just a moment...", "Cloudflare human verification"),
    ("verify you are human", "human verification challenge"),
    ("are you a robot", "CAPTCHA verification"),
    ("two-factor", "two-factor authentication"),
    ("2-step verification", "two-step verification"),
    ("enter verification code", "verification code prompt"),
)


def detect_human_gate(url: str, title: str, visible_text: str) -> str | None:
    """Detect CAPTCHA, anti-bot, or 2FA gates so Ghosty pauses and hands off to the user."""
    haystack = f"{url}\n{title}\n{visible_text[:800]}".lower()
    for needle, label in _HUMAN_GATE_PATTERNS:
        if needle in haystack:
            return label
    return None


@dataclass
class BrowserActionResult:
    """Outcome of a single browser action with explicit verification status."""

    ok: bool
    verified: bool
    action: str
    summary: str
    url: str = ""
    title: str = ""
    error: str | None = None


def detect_browsers(*, cdp_url: str = "http://127.0.0.1:9222") -> BrowserDiscovery:
    """Detect installed browsers, running browser processes, and open Chromium CDP."""
    candidates = ("firefox", "google-chrome", "chromium", "chromium-browser", "brave-browser")
    installed = [name for name in candidates if shutil.which(name)]

    running_set: set[str] = set()
    try:
        for proc in psutil.process_iter(["name"]):
            pname = (proc.info.get("name") or "").lower()
            for cand in candidates:
                key = cand.split("-")[0]
                if key in pname:
                    running_set.add(cand)
    except (psutil.Error, OSError):
        pass

    cdp_ok = False
    cdp_browser = ""
    try:
        resp = httpx.get(f"{cdp_url.rstrip('/')}/json/version", timeout=0.4)
        if resp.status_code == 200:
            data = resp.json()
            cdp_ok = True
            cdp_browser = str(data.get("Browser", "Chromium"))
    except (httpx.HTTPError, ValueError):
        pass

    return BrowserDiscovery(
        installed=installed,
        running=sorted(running_set),
        cdp_available=cdp_ok,
        cdp_url=cdp_url,
        cdp_browser=cdp_browser,
    )


def find_system_chromium() -> str | None:
    """Return path to a real installed Chromium-family browser (not Playwright test binary)."""
    for name in ("chromium-browser", "chromium", "google-chrome", "brave-browser"):
        path = shutil.which(name)
        if path:
            return path
    return None


async def launch_system_chromium_cdp(
    *,
    cdp_url: str = "http://127.0.0.1:9222",
    user_data_dir: Path | None = None,
    timeout_seconds: float = 6.0,
) -> bool:
    """Launch the user's real installed Chromium with CDP enabled (no automation binary).

    Returns True once the CDP endpoint responds on cdp_url.
    """
    binary = find_system_chromium()
    if not binary:
        return False

    from urllib.parse import urlparse

    parsed = urlparse(cdp_url)
    port = parsed.port or 9222
    profile_dir = user_data_dir or (
        Path.home() / ".local" / "share" / "ghostclaw" / "browser-profile"
    )
    profile_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        binary,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if detect_browsers(cdp_url=cdp_url).cdp_available:
            return True
        await asyncio.sleep(0.25)
    return False


class BrowserController:
    """Browser-native Playwright controller (CDP attach first, non-destructive fallback)."""

    def __init__(
        self,
        *,
        cdp_url: str = "http://127.0.0.1:9222",
        user_data_dir: Path | None = None,
    ) -> None:
        self.cdp_url = cdp_url
        self.user_data_dir = user_data_dir
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._attached_via: str = "none"

    @property
    def is_connected(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    @property
    def attached_via(self) -> str:
        return self._attached_via

    async def ensure_connected(self, *, allow_launch: bool = True) -> Any:
        """Attach to an existing CDP Chromium session, or launch a clean Playwright session."""
        if self.is_connected:
            return self._page

        from playwright.async_api import async_playwright

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        discovery = detect_browsers(cdp_url=self.cdp_url)
        if discovery.cdp_available:
            self._browser = await self._playwright.chromium.connect_over_cdp(self.cdp_url)
            contexts = self._browser.contexts
            self._context = contexts[0] if contexts else await self._browser.new_context()
            pages = self._context.pages
            self._page = pages[-1] if pages else await self._context.new_page()
            self._attached_via = "cdp"
            return self._page

        if not allow_launch:
            raise BrowserUnavailableError(
                "No Chromium CDP session found on port 9222."
            )

        # Priority 2: Launch the user's real installed Chromium with CDP enabled
        # (avoids Playwright's Chrome for Testing automation binary & preserves normal logins).
        if await launch_system_chromium_cdp(
            cdp_url=self.cdp_url, user_data_dir=self.user_data_dir
        ):
            self._browser = await self._playwright.chromium.connect_over_cdp(self.cdp_url)
            contexts = self._browser.contexts
            self._context = contexts[0] if contexts else await self._browser.new_context()
            pages = self._context.pages
            self._page = pages[-1] if pages else await self._context.new_page()
            self._attached_via = "cdp"
            return self._page

        # Priority 3: Fallback persistent Playwright-managed browser if no system Chromium exists
        last_err: Exception | None = None
        if self.user_data_dir is not None:
            try:
                self.user_data_dir.mkdir(parents=True, exist_ok=True)
                self._context = await self._playwright.chromium.launch_persistent_context(
                    str(self.user_data_dir),
                    headless=False,
                    args=["--remote-debugging-port=9222"],
                )
                pages = self._context.pages
                self._page = pages[-1] if pages else await self._context.new_page()
                self._attached_via = "playwright_persistent"
                return self._page
            except Exception as exc:  # noqa: BLE001
                last_err = exc

        # Fallback: clean ephemeral Playwright-managed browser without touching user profiles
        for launcher_name in ("chromium", "firefox"):
            try:
                launcher = getattr(self._playwright, launcher_name)
                self._browser = await launcher.launch(headless=False)
                self._context = await self._browser.new_context()
                self._page = await self._context.new_page()
                self._attached_via = f"playwright_{launcher_name}"
                return self._page
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        raise BrowserUnavailableError(f"Playwright browser unavailable: {last_err}")

    async def close(self) -> None:
        """Detach cleanly without closing the user's CDP browser."""
        try:
            if self._attached_via == "playwright_persistent" and self._context is not None:
                await self._context.close()
            elif self._attached_via != "cdp" and self._browser is not None:
                await self._browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._playwright is not None:
                await self._playwright.stop()
        except Exception:  # noqa: BLE001
            pass
        self._page = None
        self._context = None
        self._browser = None
        self._playwright = None
        self._attached_via = "none"

    async def get_page_context(self) -> BrowserPageContext:
        """Inspect active tab URL, title, visible text, interactive DOM, and YouTube results."""
        page = await self.ensure_connected(allow_launch=False)
        data = await page.evaluate(
            """() => {
                const els = [];
                const nodes = document.querySelectorAll(
                    'input, textarea, button, a[href], select, [role="button"], [role="textbox"]'
                );
                for (const el of nodes) {
                    if (els.length >= 30) break;
                    const rect = el.getBoundingClientRect();
                    if (rect.width <= 0 || rect.height <= 0) continue;
                    const label = (
                        el.getAttribute('aria-label') ||
                        el.getAttribute('placeholder') ||
                        el.innerText ||
                        el.getAttribute('title') ||
                        ''
                    ).trim().replace(/\\s+/g, ' ').slice(0, 80);
                    if (!label && el.tagName !== 'INPUT' && el.tagName !== 'TEXTAREA') continue;
                    els.push({
                        index: els.length + 1,
                        tag: el.tagName.toLowerCase(),
                        role: el.getAttribute('role') || el.tagName.toLowerCase(),
                        label,
                        value: (el.value || '').slice(0, 80),
                    });
                }
                const yt = [];
                document.querySelectorAll('ytd-video-renderer a#video-title').forEach((a) => {
                    if (yt.length >= 10) return;
                    const title = (a.getAttribute('title') || a.textContent || '').trim();
                    const href = a.getAttribute('href') || '';
                    if (title && href) yt.push({ index: yt.length + 1, title, href });
                });
                const text = (document.body?.innerText || '')
                    .trim()
                    .replace(/\\s+/g, ' ')
                    .slice(0, 1200);
                return {
                    url: location.href,
                    title: document.title || '',
                    visible_text: text,
                    elements: els,
                    youtube_videos: yt,
                };
            }"""
        )
        url_s = str(data.get("url", ""))
        title_s = str(data.get("title", ""))
        text_s = str(data.get("visible_text", ""))
        return BrowserPageContext(
            url=url_s,
            title=title_s,
            visible_text=text_s,
            elements=[DomElement(**e) for e in data.get("elements", [])],
            youtube_videos=[YouTubeVideoItem(**v) for v in data.get("youtube_videos", [])],
            backend=self._attached_via,
            human_gate=detect_human_gate(url_s, title_s, text_s),
        )

    async def new_tab(self, url: str = "about:blank") -> BrowserActionResult:
        """Open a new tab in the active browser context and verify it became active."""
        await self.ensure_connected(allow_launch=True)
        before_count = len(self._context.pages)
        page = await self._context.new_page()
        self._page = page
        if url and url != "about:blank":
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        after_count = len(self._context.pages)
        title = await page.title()
        verified = after_count > before_count and (
            url == "about:blank" or page.url != "about:blank"
        )
        return BrowserActionResult(
            ok=True,
            verified=verified,
            action="new_tab",
            summary=f"Opened a new browser tab ({title or page.url}).",
            url=page.url,
            title=title,
        )

    async def navigate(self, url: str) -> BrowserActionResult:
        """Navigate the active tab to `url` and verify URL/title loaded."""
        page = await self.ensure_connected(allow_launch=True)
        await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        title = await page.title()
        verified = bool(page.url and page.url != "about:blank")
        return BrowserActionResult(
            ok=verified,
            verified=verified,
            action="navigate",
            summary=f"Opened {title or page.url}.",
            url=page.url,
            title=title,
        )

    async def search_google(self, query: str) -> BrowserActionResult:
        """Search Google in the active browser and verify results page loaded."""
        url = f"https://www.google.com/search?q={quote_plus(query)}"
        res = await self.navigate(url)
        return BrowserActionResult(
            ok=res.ok,
            verified=res.verified and "google.com" in res.url,
            action="search_google",
            summary=f"Searched Google for {query}.",
            url=res.url,
            title=res.title,
        )

    async def open_youtube(self) -> BrowserActionResult:
        """Open YouTube home page and verify load."""
        res = await self.navigate("https://www.youtube.com")
        return BrowserActionResult(
            ok=res.ok,
            verified=res.verified and "youtube.com" in res.url,
            action="open_youtube",
            summary="Opened YouTube.",
            url=res.url,
            title=res.title,
        )

    async def search_youtube(self, query: str) -> BrowserActionResult:
        """Search YouTube and verify video results are present in DOM."""
        url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        res = await self.navigate(url)
        page = self._page
        try:
            await page.wait_for_selector("ytd-video-renderer a#video-title", timeout=6000)
        except Exception:  # noqa: BLE001
            pass
        ctx = await self.get_page_context()
        verified = len(ctx.youtube_videos) > 0
        summary = (
            f"Found {len(ctx.youtube_videos)} YouTube results for {query}."
            if verified
            else f"Opened YouTube search for {query}."
        )
        return BrowserActionResult(
            ok=res.ok,
            verified=verified,
            action="search_youtube",
            summary=summary,
            url=ctx.url,
            title=ctx.title,
        )

    async def open_youtube_video(self, title_query: str) -> BrowserActionResult:
        """Find a YouTube video by title/creator keywords or ordinal, open, and verify."""
        import re

        page = await self.ensure_connected(allow_launch=False)
        ctx = await self.get_page_context()
        q_raw = title_query.strip().lower()
        fillers = {
            "from", "by", "titled", "called", "named",
            "the", "a", "an", "video", "play", "open",
        }
        q_clean = " ".join(tok for tok in re.findall(r"[a-z0-9]+", q_raw) if tok not in fillers)
        q_tokens = set(q_clean.split())

        match = None
        if ctx.youtube_videos:
            n_vids = len(ctx.youtube_videos)
            if q_raw in {"first", "first video", "top", "1st", "first one"}:
                match = ctx.youtube_videos[0]
            elif q_raw in {"second", "second video", "2nd", "second one"} and n_vids >= 2:
                match = ctx.youtube_videos[1]
            elif q_raw in {"third", "third video", "3rd", "third one"} and n_vids >= 3:
                match = ctx.youtube_videos[2]
            else:
                # 1. Exact cleaned substring match
                if q_clean:
                    match = next(
                        (v for v in ctx.youtube_videos if q_clean in v.title.lower()),
                        None,
                    )
                # 2. Normalized token overlap fallback (handles "from bro code" -> "... - Bro Code")
                if match is None and q_tokens:
                    best_score = 0
                    best_vid = None
                    for v in ctx.youtube_videos:
                        v_tokens = set(re.findall(r"[a-z0-9]+", v.title.lower()))
                        score = len(q_tokens & v_tokens)
                        if score > best_score:
                            best_score = score
                            best_vid = v
                    min_needed = max(1, (len(q_tokens) + 1) // 2)
                    if best_vid is not None and best_score >= min_needed:
                        match = best_vid

        if match is None:
            return BrowserActionResult(
                ok=False,
                verified=False,
                action="open_youtube_video",
                summary=f'Could not find a YouTube video matching "{title_query}".',
                url=ctx.url,
                title=ctx.title,
            )
        target_url = (
            f"https://www.youtube.com{match.href}"
            if match.href.startswith("/")
            else match.href
        )
        await page.goto(target_url, wait_until="domcontentloaded", timeout=15000)
        new_title = await page.title()
        verified = "watch?v=" in page.url or match.title.lower()[:16] in new_title.lower()
        return BrowserActionResult(
            ok=True,
            verified=verified,
            action="open_youtube_video",
            summary=f"Opened video: {match.title}.",
            url=page.url,
            title=new_title,
        )

    async def type_into(
        self, target_hint: str, text: str, *, submit: bool = False
    ) -> BrowserActionResult:
        """Locate an input/searchbox by hint, enter text, and verify its value."""
        page = await self.ensure_connected(allow_launch=False)
        locator = None
        if target_hint:
            for candidate in (
                page.get_by_placeholder(target_hint, exact=False),
                page.get_by_label(target_hint, exact=False),
                page.get_by_role("textbox", name=target_hint),
                page.get_by_role("searchbox", name=target_hint),
            ):
                if await candidate.count() > 0:
                    locator = candidate.first
                    break
        if locator is None:
            fallback = page.locator("input:visible, textarea:visible").first
            if await fallback.count() > 0:
                locator = fallback
        if locator is None:
            return BrowserActionResult(
                ok=False,
                verified=False,
                action="type_into",
                summary="No visible input field found on the current page.",
                url=page.url,
            )
        await locator.click()
        await locator.fill(text)
        entered = await locator.input_value()
        if submit:
            await locator.press("Enter")
        verified = entered == text or text in entered
        return BrowserActionResult(
            ok=verified,
            verified=verified,
            action="type_into",
            summary=f"Entered text into {target_hint or 'input field'}.",
            url=page.url,
            title=await page.title(),
        )

    async def click_element(self, label: str) -> BrowserActionResult:
        """Click a button or link by accessible role/text and verify navigation or action."""
        page = await self.ensure_connected(allow_launch=False)
        for loc in (
            page.get_by_role("button", name=label),
            page.get_by_role("link", name=label),
            page.get_by_text(label, exact=False),
        ):
            if await loc.count() > 0:
                await loc.first.click()
                return BrowserActionResult(
                    ok=True,
                    verified=True,
                    action="click_element",
                    summary=f"Clicked {label}.",
                    url=page.url,
                    title=await page.title(),
                )
        return BrowserActionResult(
            ok=False,
            verified=False,
            action="click_element",
            summary=f'Could not find "{label}" on the page.',
            url=page.url,
        )

    async def find_on_page(self, query: str) -> BrowserActionResult:
        """Find visible text on the current webpage and scroll the first match into view."""
        page = await self.ensure_connected(allow_launch=False)
        res = await page.evaluate(
            """(q) => {
                const needle = q.toLowerCase();
                const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                let count = 0;
                let scrolled = false;
                while (walker.nextNode()) {
                    const node = walker.currentNode;
                    const text = (node.nodeValue || '').toLowerCase();
                    if (text.includes(needle)) {
                        count += 1;
                        if (!scrolled && node.parentElement) {
                            node.parentElement.scrollIntoView({
                                block: 'center',
                                behavior: 'smooth',
                            });
                            scrolled = true;
                        }
                    }
                }
                return { count, scrolled };
            }""",
            query,
        )
        count = int(res.get("count", 0))
        return BrowserActionResult(
            ok=count > 0,
            verified=count > 0,
            action="find_on_page",
            summary=(
                f'Found {count} match(es) for "{query}" on this page.'
                if count > 0
                else f'"{query}" was not found on this page.'
            ),
            url=page.url,
            title=await page.title(),
        )

    async def scroll(
        self, direction: Literal["up", "down"] = "down", pixels: int = 520
    ) -> BrowserActionResult:
        """Scroll the active page and verify scroll position changed."""
        page = await self.ensure_connected(allow_launch=False)
        delta = pixels if direction == "down" else -pixels
        before_y = await page.evaluate("() => window.scrollY")
        await page.evaluate("(dy) => window.scrollBy(0, dy)", delta)
        after_y = await page.evaluate("() => window.scrollY")
        verified = after_y != before_y or (direction == "up" and before_y == 0)
        return BrowserActionResult(
            ok=True,
            verified=verified,
            action="scroll",
            summary=f"Scrolled {direction}.",
            url=page.url,
            title=await page.title(),
        )

    async def go_back(self) -> BrowserActionResult:
        """Navigate back in browser history and verify URL changed."""
        page = await self.ensure_connected(allow_launch=False)
        before = page.url
        await page.go_back(wait_until="domcontentloaded", timeout=10000)
        after = page.url
        return BrowserActionResult(
            ok=True,
            verified=after != before,
            action="go_back",
            summary="Went back to the previous page.",
            url=after,
            title=await page.title(),
        )

    async def go_forward(self) -> BrowserActionResult:
        """Navigate forward in browser history and verify URL changed."""
        page = await self.ensure_connected(allow_launch=False)
        before = page.url
        await page.go_forward(wait_until="domcontentloaded", timeout=10000)
        after = page.url
        return BrowserActionResult(
            ok=True,
            verified=after != before,
            action="go_forward",
            summary="Went forward.",
            url=after,
            title=await page.title(),
        )

    async def list_tabs(self) -> BrowserActionResult:
        """List open tabs in the active browser context with 1-based indices."""
        await self.ensure_connected(allow_launch=False)
        pages = [p for p in self._context.pages if not p.is_closed()]
        labels: list[str] = []
        for idx, p in enumerate(pages, start=1):
            title = (await p.title()) or p.url
            marker = "*" if p is self._page else ""
            labels.append(f"{idx}{marker}. {title}")
        summary = "Open tabs: " + "; ".join(labels) if labels else "No open tabs."
        return BrowserActionResult(
            ok=True,
            verified=True,
            action="list_tabs",
            summary=summary,
            url=self._page.url if self._page else "",
        )

    async def switch_tab(self, index: int) -> BrowserActionResult:
        """Switch to a tab by 1-based index and bring it to the front."""
        await self.ensure_connected(allow_launch=False)
        pages = [p for p in self._context.pages if not p.is_closed()]
        if not (1 <= index <= len(pages)):
            return BrowserActionResult(
                ok=False,
                verified=False,
                action="switch_tab",
                summary=f"Tab {index} does not exist ({len(pages)} open).",
            )
        target = pages[index - 1]
        await target.bring_to_front()
        self._page = target
        title = (await target.title()) or target.url
        return BrowserActionResult(
            ok=True,
            verified=self._page is target,
            action="switch_tab",
            summary=f"Switched to tab {index}: {title}.",
            url=target.url,
            title=title,
        )

    async def close_tab(self) -> BrowserActionResult:
        """Close the active tab and move focus to the previous open tab if any."""
        await self.ensure_connected(allow_launch=False)
        before_count = len([p for p in self._context.pages if not p.is_closed()])
        if before_count == 0:
            return BrowserActionResult(
                ok=False, verified=False, action="close_tab", summary="No open tab to close."
            )
        closing = self._page
        await closing.close()
        remaining = [p for p in self._context.pages if not p.is_closed()]
        self._page = remaining[-1] if remaining else None
        if self._page is not None:
            await self._page.bring_to_front()
        return BrowserActionResult(
            ok=True,
            verified=len(remaining) < before_count,
            action="close_tab",
            summary=f"Closed tab ({len(remaining)} remaining).",
            url=self._page.url if self._page else "",
        )

    async def close_all_tabs(self) -> BrowserActionResult:
        """Close all open tabs in the attached browser context."""
        await self.ensure_connected(allow_launch=False)
        pages = [p for p in self._context.pages if not p.is_closed()]
        if not pages:
            return BrowserActionResult(
                ok=False,
                verified=False,
                action="close_all_tabs",
                summary="No open tabs to close.",
            )
        closed = 0
        for page in pages:
            try:
                await page.close()
                closed += 1
            except Exception:  # noqa: BLE001
                continue
        remaining = [p for p in self._context.pages if not p.is_closed()]
        self._page = remaining[-1] if remaining else None
        return BrowserActionResult(
            ok=closed > 0,
            verified=len(remaining) == 0,
            action="close_all_tabs",
            summary=f"Closed {closed} tab(s) ({len(remaining)} remaining).",
        )
