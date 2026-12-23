"""Lightweight outbound MCP client bridge for controlling the Metrolist music app."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from mcp.client.sse import sse_client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from mcp import ClientSession


@dataclass(frozen=True)
class MetrolistTool:
    """Compact summary of a tool advertised by Metrolist's MCP server."""

    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MetrolistResult:
    """Outcome of a Metrolist MCP action (never includes secret tokens)."""

    ok: bool
    summary: str
    tool_name: str | None = None
    error: str | None = None


_ACTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "play": ("play", "search_and_play", "play_track", "play_song"),
    "pause": ("pause", "toggle_play", "play_pause"),
    "resume": ("resume", "play", "toggle_play", "play_pause"),
    "next": ("next", "skip"),
    "previous": ("previous", "prev", "back"),
    "stop": ("stop", "pause"),
    "status": ("now_playing", "current", "status", "playing", "state"),
    "search": ("search", "find"),
}


def pick_tool(tools: list[MetrolistTool], action: str) -> MetrolistTool | None:
    """Select the best matching advertised tool for a music action."""
    if not tools:
        return None
    keywords = _ACTION_KEYWORDS.get(action.lower(), (action.lower(),))
    # Exact match first
    for kw in keywords:
        for t in tools:
            if t.name.lower() == kw:
                return t
    # Substring match second (prefer shorter more specific names)
    for kw in keywords:
        matches = [t for t in tools if kw in t.name.lower()]
        if matches:
            return min(matches, key=lambda t: len(t.name))
    return None


def build_tool_args(tool: MetrolistTool, query: str | None = None) -> dict[str, Any]:
    """Populate the first matching string argument when a query is supplied."""
    if not query:
        return {}
    props = tool.input_schema.get("properties")
    if not isinstance(props, dict) or not props:
        return {}
    for preferred in ("query", "q", "title", "song", "track", "name", "keyword", "search"):
        if preferred in props:
            return {preferred: query}
    # Fallback to first required string property, else first property
    required = tool.input_schema.get("required") or []
    for key in required:
        if key in props:
            return {key: query}
    first_key = next(iter(props.keys()))
    return {first_key: query}


def _extract_result_text(result: Any) -> str:
    content = getattr(result, "content", None) or []
    parts: list[str] = []
    for item in content:
        txt = getattr(item, "text", None)
        if txt:
            parts.append(str(txt).strip())
    return "\n".join(parts)


def _extract_json_items(raw_text: str) -> list[dict[str, Any]]:
    """Parse a JSON list (or dict containing a list) returned by Metrolist MCP tools."""
    try:
        data = json.loads(raw_text)
    except (ValueError, TypeError):
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("songs", "results", "tracks", "items", "playlists", "data"):
            val = data.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
        return [data]
    return []


def _format_now_playing(raw_text: str) -> str:
    try:
        data = json.loads(raw_text)
    except (ValueError, TypeError):
        return raw_text[:300] or "Nothing playing right now."
    if not isinstance(data, dict):
        return raw_text[:300]
    title = str(data.get("title") or data.get("song") or "").strip()
    artist = str(data.get("artist") or data.get("artists") or "").strip()
    is_playing = data.get("is_playing")
    if title:
        state = "Playing" if is_playing else "Paused"
        return f"{state}: {title}" + (f" — {artist}" if artist else "") + "."
    if is_playing is False:
        return "Playback is paused."
    if is_playing is True:
        return "Playback is active."
    return raw_text[:300]


def _unwrap_exception(exc: BaseException) -> str:
    """Extract the root cause from anyio ExceptionGroup/TaskGroup errors safely."""
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        return "; ".join(_unwrap_exception(sub) for sub in exc.exceptions[:2])
    return f"{type(exc).__name__}: {exc}"


class MetrolistMCPClient:
    """Connects to Metrolist's local MCP server using Streamable HTTP (SSE fallback)."""

    def __init__(self, *, url: str | None = None, token: str | None = None) -> None:
        self.url = (url or "").strip() or None
        self.token = (token or "").strip() or None
        self._cached_tools: list[MetrolistTool] | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.url)

    def _headers(self) -> dict[str, str]:
        if self.token:
            return {"Authorization": f"Bearer {self.token}"}
        return {}

    async def _with_session(self, fn: Any) -> Any:
        if not self.url:
            raise RuntimeError("Metrolist MCP URL is not configured (GHOSTCLAW_METROLIST_MCP_URL).")
        headers = self._headers()
        last_err: Exception | None = None

        # 1. Preferred: Streamable HTTP transport
        try:
            async with create_mcp_http_client(headers=headers) as http_client:
                async with streamable_http_client(self.url, http_client=http_client) as (
                    read_stream,
                    write_stream,
                ):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        return await fn(session)
        except Exception as exc:  # noqa: BLE001
            last_err = exc

        # 2. Fallback: SSE transport
        try:
            async with sse_client(self.url, headers=headers) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    return await fn(session)
        except Exception as exc:  # noqa: BLE001
            detail = _unwrap_exception(last_err) if last_err else _unwrap_exception(exc)
            sse_detail = _unwrap_exception(exc)
            raise RuntimeError(
                f"Could not reach Metrolist MCP at {self.url}: "
                f"http=[{detail}] sse=[{sse_detail}]"
            ) from exc

    async def list_tools(self, *, refresh: bool = False) -> list[MetrolistTool]:
        """Discover and cache tools exposed by Metrolist."""
        if self._cached_tools is not None and not refresh:
            return self._cached_tools

        async def _op(session: ClientSession) -> list[MetrolistTool]:
            res = await session.list_tools()
            return [
                MetrolistTool(
                    name=t.name,
                    description=t.description or "",
                    input_schema=dict(
                        getattr(t, "input_schema", None)
                        or getattr(t, "inputSchema", None)
                        or {}
                    ),
                )
                for t in res.tools
            ]

        tools = await self._with_session(_op)
        self._cached_tools = tools
        return tools

    async def wait_until_ready(
        self, *, timeout_s: float = 8.0, poll_interval_s: float = 0.5
    ) -> bool:
        """Poll Metrolist's MCP endpoint until it accepts tool discovery or times out."""
        if not self.is_configured:
            return False
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                await self.list_tools(refresh=True)
                return True
            except RuntimeError:
                await asyncio.sleep(poll_interval_s)
        return False

    async def _call_tool(self, name: str, args: dict[str, Any]) -> tuple[bool, str]:
        async def _op(session: ClientSession) -> Any:
            return await session.call_tool(name, args)

        res = await self._with_session(_op)
        is_err = bool(getattr(res, "is_error", getattr(res, "isError", False)))
        return (not is_err), _extract_result_text(res)

    async def run_action(self, action: str, query: str | None = None) -> MetrolistResult:
        """Execute a Metrolist music action using its real MCP tool schemas."""
        if not self.is_configured:
            return MetrolistResult(
                ok=False,
                summary="Metrolist MCP is not configured. Set GHOSTCLAW_METROLIST_MCP_URL in .env.",
                error="not_configured",
            )
        try:
            tools = await self.list_tools()
        except RuntimeError as exc:
            return MetrolistResult(ok=False, summary=str(exc), error=str(exc))

        tool_names = {t.name for t in tools}
        act = action.lower()

        try:
            # 1. Exact Metrolist playback_control(action=...)
            if "playback_control" in tool_names and act in {
                "pause",
                "resume",
                "toggle",
                "next",
                "previous",
                "stop",
            }:
                ctrl = "pause" if act == "stop" else act
                ok, text = await self._call_tool("playback_control", {"action": ctrl})
                summary = text[:300] or f"Metrolist: {ctrl}."
                return MetrolistResult(
                    ok=ok,
                    summary=summary,
                    tool_name="playback_control",
                    error=None if ok else summary,
                )

            # 2. Exact Metrolist now_playing()
            if "now_playing" in tool_names and act == "status":
                ok, text = await self._call_tool("now_playing", {})
                summary = _format_now_playing(text) if ok else (text[:300] or "Status failed.")
                return MetrolistResult(
                    ok=ok, summary=summary, tool_name="now_playing", error=None if ok else summary
                )

            # 3. Exact Metrolist list_playlists()
            if "list_playlists" in tool_names and act == "playlists":
                ok, text = await self._call_tool("list_playlists", {})
                items = _extract_json_items(text) if ok else []
                if items:
                    names = [
                        str(p.get("name") or p.get("title") or p.get("id") or "?") for p in items
                    ]
                    summary = "Playlists: " + ", ".join(names[:15])
                else:
                    summary = text[:300] or "No playlists found."
                return MetrolistResult(
                    ok=ok,
                    summary=summary,
                    tool_name="list_playlists",
                    error=None if ok else summary,
                )

            # 4. Exact Metrolist play_playlist -> list_playlists() + play(playlist_id=...)
            if {"list_playlists", "play"} <= tool_names and act == "playlist" and query:
                ok_p, raw_p = await self._call_tool("list_playlists", {})
                if not ok_p:
                    return MetrolistResult(
                        ok=False, summary=raw_p[:300], tool_name="list_playlists"
                    )
                items = _extract_json_items(raw_p)

                def _norm(s: str) -> str:
                    return re.sub(r"[\s\-_]+", "", s.lower()).strip()

                cleaned_q = re.sub(r"^(?:named|called|titled)\s+", "", query.strip(), flags=re.I)
                q_low = cleaned_q.lower()
                q_norm = _norm(cleaned_q)
                match = next(
                    (
                        p
                        for p in items
                        if str(p.get("id") or p.get("playlist_id") or "").lower() == q_low
                        or q_low == str(p.get("name") or p.get("title") or "").lower()
                    ),
                    None,
                )
                if match is None and q_norm:
                    match = next(
                        (
                            p
                            for p in items
                            if q_norm in _norm(str(p.get("name") or p.get("title") or ""))
                        ),
                        None,
                    )
                if match is None:
                    avail = ", ".join(
                        str(p.get("name") or p.get("title") or "?") for p in items[:10]
                    )
                    hint = f" (available: {avail})" if avail else ""
                    return MetrolistResult(
                        ok=False,
                        summary=f'No Metrolist playlist matching "{cleaned_q}"{hint}.',
                        tool_name="list_playlists",
                        error="playlist_not_found",
                    )
                pid = str(match.get("id") or match.get("playlist_id"))
                pname = str(match.get("name") or match.get("title") or pid)
                ok_play, play_txt = await self._call_tool("play", {"playlist_id": pid})
                summary = (
                    f"Playing playlist: {pname}." if ok_play else (play_txt[:300] or "Failed.")
                )
                return MetrolistResult(
                    ok=ok_play,
                    summary=summary,
                    tool_name="play",
                    error=None if ok_play else summary,
                )

            # 5. Exact Metrolist play(query) -> search_songs(query) + play(video_ids=[...])
            if {"search_songs", "play"} <= tool_names and act == "play" and query:
                ok_s, raw_s = await self._call_tool("search_songs", {"query": query, "limit": 5})
                if not ok_s:
                    return MetrolistResult(
                        ok=False, summary=raw_s[:300], tool_name="search_songs", error=raw_s[:300]
                    )
                songs = _extract_json_items(raw_s)
                first = next(
                    (s for s in songs if s.get("video_id") or s.get("videoId") or s.get("id")),
                    None,
                )
                if first is None:
                    return MetrolistResult(
                        ok=False,
                        summary=f'No songs found on Metrolist for "{query}".',
                        tool_name="search_songs",
                        error="song_not_found",
                    )
                vid = str(first.get("video_id") or first.get("videoId") or first.get("id"))
                title = str(first.get("title") or first.get("name") or query)
                artist = str(first.get("artist") or first.get("artists") or "").strip()
                ok_play, play_txt = await self._call_tool("play", {"video_ids": [vid]})
                label = f"{title} — {artist}" if artist else title
                summary = f"Playing {label}." if ok_play else (play_txt[:300] or "Play failed.")
                return MetrolistResult(
                    ok=ok_play,
                    summary=summary,
                    tool_name="play",
                    error=None if ok_play else summary,
                )

            # 6. Generic fallback for other MCP music servers
            tool = pick_tool(tools, act)
            if tool is None:
                names_s = ", ".join(t.name for t in tools[:8]) or "none"
                return MetrolistResult(
                    ok=False,
                    summary=f"Metrolist has no tool matching '{action}' (available: {names_s}).",
                    error="tool_not_found",
                )
            args = build_tool_args(tool, query=query)
            ok, text = await self._call_tool(tool.name, args)
            summary = text[:300] or (
                f"Metrolist: {action} ({query})" if query else f"Metrolist: {action} done."
            )
            return MetrolistResult(
                ok=ok, summary=summary, tool_name=tool.name, error=None if ok else summary
            )
        except RuntimeError as exc:
            return MetrolistResult(ok=False, summary=str(exc), error=str(exc))
