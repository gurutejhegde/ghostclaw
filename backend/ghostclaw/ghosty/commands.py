"""Computer-use command grammar and zero-latency instant command recognizer for Ghosty."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

MAX_TYPE_CHARS = 500
MAX_OPEN_CHARS = 80
NOTCH_PX = 120
DEFAULT_NOTCHES = 3
PAGE_FRACTION = 0.85

VERBS = {
    "move",
    "click",
    "double",
    "drag",
    "scroll",
    "type",
    "press",
    "wait",
    "open",
    "close_app",
    "open_tab",
    "list_tabs",
    "switch_tab",
    "close_tab",
    "close_all_tabs",
    "minimize_window",
    "maximize_window",
    "restore_window",
    "focus_window",
    "navigate",
    "search_google",
    "search_youtube",
    "open_video",
    "find_text",
    "back",
    "forward",
    "music_play",
    "music_pause",
    "music_resume",
    "music_next",
    "music_prev",
    "music_stop",
    "music_status",
    "music_playlists",
    "music_playlist",
    "say",
    "done",
}

VERB_ALIASES = {
    "doubleclick": "double",
    "double_click": "double",
    "dblclick": "double",
    "key": "press",
    "hotkey": "press",
    "keypress": "press",
    "sleep": "wait",
    "finish": "done",
    "write": "type",
}

MUTATING_VERBS = {
    "click", "double", "drag", "type", "press", "scroll", "open", "close_app",
    "open_tab", "switch_tab", "close_tab", "close_all_tabs", "navigate", "search_google",
    "minimize_window", "maximize_window", "restore_window", "focus_window",
    "search_youtube", "open_video", "back", "forward",
    "music_play", "music_playlist", "music_pause", "music_resume",
    "music_next", "music_prev", "music_stop",
}

_POLITE_PREFIX = re.compile(
    r"^(?:hey\s+ghosty[,\s]+|ghosty[,\s]+|please\s+|can\s+you\s+|could\s+you\s+)+",
    re.I,
)
_PLEASE_SUFFIX = re.compile(r"\s+please[.!]*$", re.I)
_TASKY = re.compile(
    r"\b(and|then|into|onto|about|after|before|until|because|which|while)\b|[,;!?]",
    re.I,
)
_OPEN_CMD = re.compile(r"^open\s+(.+)$", re.I)
_OPEN_VIDEO_CMD = re.compile(
    r"^(?:open|play|find)\s+(?:the\s+|a\s+)?video(?:\s+(?:titled|called|named|from|by))?\s+(.+)$",
    re.I,
)
_MUSIC_PLAY_CMD = re.compile(
    r"^play\s+(?:(?:the|a|my)\s+)?(?:(?:song|track|music)(?:\s+(?:named|called|titled))?\s+)?"
    r"(.+?)(?:\s+on\s+metrolist)?$",
    re.I,
)
_MUSIC_PLAYLIST_CMD = re.compile(
    r"^play\s+(?:(?:the|my)\s+)?playlist(?:\s+(?:named|called|titled))?\s+"
    r"(.+?)(?:\s+on\s+metrolist)?$",
    re.I,
)
_FIND_ON_PAGE_CMD = re.compile(
    r"^find\s+(.+?)\s+on\s+(?:this\s+)?page$", re.I
)
_TYPE_INTO_CMD = re.compile(
    r"^type\s+[\"']?(.+?)[\"']?\s+(?:into|in)\s+(?:the\s+)?(.+)$", re.I
)
_CLICK_TARGET_CMD = re.compile(r"^click\s+(?:on\s+)?(.+)$", re.I)
_SEARCH_YT_CMD = re.compile(r"^(?:search\s+youtube(?:\s+for)?|youtube)\s+(.+)$", re.I)
_SEARCH_WEB_CMD = re.compile(
    r"^(?:search(?:\s+(?:google|the\s+web))?(?:\s+for)?|google)\s+(.+)$", re.I
)
_TYPE_CMD = re.compile(r"^type\s+(.+)$", re.I)

_KNOWN_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "reddit": "https://www.reddit.com",
    "wikipedia": "https://www.wikipedia.org",
}
_PRESS_CMD = re.compile(r"^(?:press|hit)\s+([a-z0-9_+\-]+)$", re.I)
_SCROLL_CMD = re.compile(
    r"^scroll\s+(up|down)(?:\s+(\d+)\s*(pages?|notches?|lines?)?)?$", re.I
)
_PAGE_CMD = re.compile(r"^page\s+(up|down)$", re.I)
_AGAIN_CMD = re.compile(r"^(?:again|do\s+that\s+again|a\s+little\s+more|one\s+more\s+page)$", re.I)


@dataclass(frozen=True)
class GhostyCommand:
    """Parsed single-line computer-use command."""

    verb: str
    args: dict[str, object] = field(default_factory=dict)
    raw: str = ""

    @property
    def is_mutating(self) -> bool:
        return self.verb in MUTATING_VERBS


def _strip_markdown_prefix(line: str) -> str:
    s = line.strip()
    s = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", s)
    return s.strip("`").strip()


def parse_command_line(line: str) -> GhostyCommand | None:
    """Parse a canonical single-line command into a GhostyCommand, or None if prose."""
    cleaned = _strip_markdown_prefix(line)
    if not cleaned:
        return None
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        tokens = cleaned.split()
    if not tokens:
        return None

    verb = VERB_ALIASES.get(tokens[0].lower(), tokens[0].lower())
    if verb not in VERBS:
        return None

    rest = tokens[1:]
    try:
        if verb in {"move", "double"} and len(rest) >= 2:
            return GhostyCommand(verb, {"x": int(rest[0]), "y": int(rest[1])}, cleaned)
        if verb == "click" and len(rest) >= 1:
            if rest[0].startswith("#") and rest[0][1:].isdigit():
                return GhostyCommand("click", {"element_index": int(rest[0][1:])}, cleaned)
            try:
                x, y = int(rest[0]), int(rest[1])
                button = rest[2].lower() if len(rest) >= 3 else "left"
                return GhostyCommand("click", {"x": x, "y": y, "button": button}, cleaned)
            except (IndexError, ValueError):
                target_name = " ".join(rest).strip("\"'")
                return GhostyCommand("click", {"target_name": target_name}, cleaned)
        if verb == "drag" and len(rest) >= 4:
            return GhostyCommand(
                "drag",
                {"x1": int(rest[0]), "y1": int(rest[1]), "x2": int(rest[2]), "y2": int(rest[3])},
                cleaned,
            )
        if verb == "scroll" and len(rest) >= 4:
            return GhostyCommand(
                "scroll",
                {"x": int(rest[0]), "y": int(rest[1]), "dx": int(rest[2]), "dy": int(rest[3])},
                cleaned,
            )
        if verb == "type" and rest:
            text = " ".join(rest)[:MAX_TYPE_CHARS]
            return GhostyCommand("type", {"text": text}, cleaned)
        if verb == "press" and rest:
            return GhostyCommand("press", {"combo": rest[0].lower()}, cleaned)
        if verb == "wait" and rest:
            return GhostyCommand("wait", {"ms": max(0, int(rest[0]))}, cleaned)
        if verb in {"open_tab", "list_tabs", "close_tab", "close_all_tabs", "back", "forward"}:
            return GhostyCommand(verb, {}, cleaned)
        if verb in {
            "minimize_window", "maximize_window", "restore_window", "focus_window"
        } and rest:
            target = " ".join(rest)[:MAX_OPEN_CHARS]
            return GhostyCommand(verb, {"target": target}, cleaned)
        if verb in {
            "music_pause",
            "music_resume",
            "music_next",
            "music_prev",
            "music_stop",
            "music_status",
            "music_playlists",
        }:
            return GhostyCommand(verb, {}, cleaned)
        if verb in {"music_play", "music_playlist"} and rest:
            return GhostyCommand(verb, {"query": " ".join(rest)}, cleaned)
        if verb == "switch_tab" and rest and rest[0].isdigit():
            return GhostyCommand("switch_tab", {"index": int(rest[0])}, cleaned)
        if verb in {"search_google", "search_youtube", "find_text"} and rest:
            return GhostyCommand(verb, {"query": " ".join(rest)}, cleaned)
        if verb == "open_video" and rest:
            return GhostyCommand(verb, {"title": " ".join(rest)}, cleaned)
        if verb == "navigate" and rest:
            return GhostyCommand(verb, {"url": rest[0]}, cleaned)
        if verb in {"open", "close_app", "say", "done"} and rest:
            val = " ".join(rest)[:MAX_OPEN_CHARS if verb in {"open", "close_app"} else 300]
            key = "target" if verb in {"open", "close_app"} else "text"
            return GhostyCommand(verb, {key: val}, cleaned)
    except ValueError:
        return None
    return None


def match_instant_command(
    text: str,
    *,
    frame_width: int = 1280,
    frame_height: int = 720,
    last_scroll_dy: int | None = None,
) -> GhostyCommand | None:
    """Match simple natural-language commands locally without an LLM call."""
    s = _POLITE_PREFIX.sub("", text.strip())
    s = _PLEASE_SUFFIX.sub("", s).strip().rstrip(".")
    if not s or _TASKY.search(s):
        return None

    low = s.lower()
    cx, cy = frame_width // 2, frame_height // 2

    # Instant navigation / editing shortcuts (Linux/X11/Wayland conventions)
    shortcuts: dict[str, str] = {
        "next tab": "ctrl+tab",
        "previous tab": "ctrl+shift+tab",
        "prev tab": "ctrl+shift+tab",
        "new tab": "new_tab",
        "open tab": "new_tab",
        "open a tab": "new_tab",
        "open new tab": "new_tab",
        "open a new tab": "new_tab",
        "open a new browser tab": "new_tab",
        "create tab": "new_tab",
        "create a tab": "new_tab",
        "create a new tab": "new_tab",
        "close tab": "ctrl+w",
        "zoom in": "ctrl+equal",
        "zoom out": "ctrl+minus",
        "find": "ctrl+f",
        "reload": "ctrl+r",
        "refresh": "ctrl+r",
        "go back": "back",
        "back": "back",
        "go forward": "forward",
        "forward": "forward",
        "undo": "ctrl+z",
        "pause music": "music_pause",
        "pause song": "music_pause",
        "pause playback": "music_pause",
        "resume music": "music_resume",
        "continue music": "music_resume",
        "resume song": "music_resume",
        "next song": "music_next",
        "next track": "music_next",
        "skip song": "music_next",
        "skip track": "music_next",
        "previous song": "music_prev",
        "previous track": "music_prev",
        "prev song": "music_prev",
        "stop music": "music_stop",
        "stop song": "music_stop",
        "what's playing": "music_status",
        "whats playing": "music_status",
        "what song is playing": "music_status",
        "now playing": "music_status",
        "list playlists": "music_playlists",
        "list_playlists": "music_playlists",
        "show playlists": "music_playlists",
        "my playlists": "music_playlists",
    }
    if low in shortcuts:
        target_act = shortcuts[low]
        if target_act == "new_tab":
            return GhostyCommand("open_tab", {}, "open_tab")
        if target_act in {"back", "forward"} or target_act.startswith("music_"):
            return GhostyCommand(target_act, {}, target_act)
        return GhostyCommand("press", {"combo": target_act}, f"press {target_act}")

    if low in {"click", "left click"}:
        return GhostyCommand(
            "click", {"x": cx, "y": cy, "button": "left"}, f"click {cx} {cy} left"
        )
    if low == "right click":
        return GhostyCommand(
            "click", {"x": cx, "y": cy, "button": "right"}, f"click {cx} {cy} right"
        )
    if low == "double click":
        return GhostyCommand("double", {"x": cx, "y": cy}, f"double {cx} {cy}")

    if m := _CLICK_TARGET_CMD.match(s):
        tgt = m.group(1).strip().strip("\"'")
        coords = tgt.split()
        if len(coords) >= 2 and coords[0].lstrip("-").isdigit() and coords[1].lstrip("-").isdigit():
            return GhostyCommand(
                "click",
                {"x": int(coords[0]), "y": int(coords[1]), "button": "left"},
                f"click {coords[0]} {coords[1]} left",
            )
        if tgt.startswith("#") and tgt[1:].isdigit():
            return GhostyCommand("click", {"element_index": int(tgt[1:])}, f"click {tgt}")
        if tgt:
            return GhostyCommand("click", {"target_name": tgt}, f'click "{tgt}"')

    if m := _SCROLL_CMD.match(s):
        direction = m.group(1).lower()
        count = int(m.group(2)) if m.group(2) else DEFAULT_NOTCHES
        unit = (m.group(3) or "notch").lower()
        if "page" in unit:
            mag = round(frame_height * PAGE_FRACTION) * count
        else:
            mag = NOTCH_PX * min(count, 30)
        dy = mag if direction == "up" else -mag
        return GhostyCommand(
            "scroll", {"x": cx, "y": cy, "dx": 0, "dy": dy}, f"scroll {cx} {cy} 0 {dy}"
        )

    if m := _PAGE_CMD.match(s):
        mag = round(frame_height * PAGE_FRACTION)
        dy = mag if m.group(1).lower() == "up" else -mag
        return GhostyCommand(
            "scroll", {"x": cx, "y": cy, "dx": 0, "dy": dy}, f"scroll {cx} {cy} 0 {dy}"
        )

    if _AGAIN_CMD.match(s) and last_scroll_dy is not None:
        dy = last_scroll_dy // 2 if "little" in low else last_scroll_dy
        return GhostyCommand(
            "scroll", {"x": cx, "y": cy, "dx": 0, "dy": dy}, f"scroll {cx} {cy} 0 {dy}"
        )

    if m := _PRESS_CMD.match(s):
        combo = m.group(1).lower()
        return GhostyCommand("press", {"combo": combo}, f"press {combo}")

    if m := _OPEN_VIDEO_CMD.match(s):
        vtitle = m.group(1).strip().strip("\"'")
        if vtitle:
            return GhostyCommand("open_video", {"title": vtitle}, f'open_video "{vtitle}"')

    if m := _MUSIC_PLAYLIST_CMD.match(s):
        pname = m.group(1).strip().strip("\"'")
        if pname:
            return GhostyCommand("music_playlist", {"query": pname}, f'music_playlist "{pname}"')

    if m := _MUSIC_PLAY_CMD.match(s):
        song = m.group(1).strip().strip("\"'")
        if song and not song.lower().startswith("the video"):
            return GhostyCommand("music_play", {"query": song}, f'music_play "{song}"')

    if m := _FIND_ON_PAGE_CMD.match(s):
        needle = m.group(1).strip().strip("\"'")
        if needle:
            return GhostyCommand("find_text", {"query": needle}, f'find_text "{needle}"')

    if m := _TYPE_INTO_CMD.match(s):
        payload = m.group(1).strip()[:MAX_TYPE_CHARS]
        target_hint = m.group(2).strip().strip("\"'")
        if payload:
            return GhostyCommand(
                "type", {"text": payload, "target_hint": target_hint}, f'type "{payload}"'
            )

    if m := _SEARCH_YT_CMD.match(s):
        q = m.group(1).strip()
        if q:
            return GhostyCommand("search_youtube", {"query": q}, f'search_youtube "{q}"')

    if m := _SEARCH_WEB_CMD.match(s):
        q = m.group(1).strip()
        if q:
            return GhostyCommand("search_google", {"query": q}, f'search_google "{q}"')

    if m := _OPEN_CMD.match(s):
        from ghostclaw.execution.app_controller import DEFAULT_ALLOWED_APPS

        target = m.group(1).strip().strip("\"'")
        t_low = target.lower()
        if target:
            site_url = _KNOWN_SITES.get(t_low)
            if site_url:
                return GhostyCommand("open", {"target": site_url}, f'open "{site_url}"')
            if t_low in DEFAULT_ALLOWED_APPS or t_low in {
                "browser", "chrome", "chromium", "firefox", "metrolist"
            }:
                resolved = "chrome" if t_low == "browser" else t_low
                return GhostyCommand("open", {"target": resolved}, f'open "{resolved}"')
            if (
                "." in target
                and " " not in target
                and not target.startswith(("http://", "https://", "/", "~"))
            ):
                url = f"https://{target}"
                return GhostyCommand("open", {"target": url}, f'open "{url}"')
            # Do NOT greedily hijack unknown multi-word phrases into `open_target`.
            return None

    if m := _TYPE_CMD.match(s):
        payload = m.group(1).strip().strip("\"'")
        if payload:
            return GhostyCommand("type", {"text": payload[:MAX_TYPE_CHARS]}, f'type "{payload}"')

    return None
