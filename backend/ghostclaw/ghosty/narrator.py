"""Dedicated natural-speech narration layer for Ghosty.

Ensures TTS never speaks raw JSON, coordinates, key codes, IDs, or debug output.
"""

from __future__ import annotations

import re

_COORDS_RE = re.compile(r"\b\d{2,5}\s+\d{2,5}(?:\s+-?\d+){0,2}\b")
_PAREN_COORDS_RE = re.compile(r"\(\s*\d+\s*,\s*\d+\s*\)")
_HEX_RE = re.compile(r"\b0x[0-9a-fA-F]+\b")
_ID_RE = re.compile(r"\b(?:appr|node|conv|msg|frame)_[0-9a-zA-Z]+\b")
_BRACKET_TAG_RE = re.compile(r"\[(?:dry_run|guide|live|ghosty(?::[a-z]+)?)\]\s*", re.I)


def sanitize_for_speech(text: str) -> str:
    """Strip technical artifacts (JSON, coords, hex codes, IDs, backticks) from speech."""
    cleaned = text.strip()
    if not cleaned:
        return ""
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return "Done."
    cleaned = _BRACKET_TAG_RE.sub("", cleaned)
    cleaned = _ID_RE.sub("", cleaned)
    cleaned = _HEX_RE.sub("", cleaned)
    cleaned = _PAREN_COORDS_RE.sub("", cleaned)
    cleaned = _COORDS_RE.sub("", cleaned)
    cleaned = cleaned.replace("`", "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" .,:;-")
    return f"{cleaned}." if cleaned and not cleaned.endswith((".", "!", "?")) else cleaned


def narrate_action(
    *,
    verb: str | None = None,
    args: dict[str, object] | None = None,
    mode: str = "dry_run",
    state: str = "running",
    fallback_text: str = "",
) -> str:
    """Produce short, natural, contextual speech for a Ghosty action or state change."""
    if state == "paused":
        return "Ghosty is paused. Say resume whenever you're ready."
    if state == "stopped":
        return "Stopped and cleared the current task."

    args = args or {}
    prefix = "Preview: " if mode == "dry_run" else ""

    if verb == "open_tab":
        return f"{prefix}Opened a new browser tab."
    if verb == "back":
        return f"{prefix}Went back."
    if verb == "forward":
        return f"{prefix}Went forward."
    if verb == "search_google":
        return f"{prefix}Searching Google for {args.get('query', '')}."
    if verb == "search_youtube":
        return f"{prefix}Searching YouTube for {args.get('query', '')}."
    if verb == "open_video":
        return f"{prefix}Opening video {args.get('title', '')}."
    if verb == "find_text":
        return f"{prefix}Searching the page for {args.get('query', '')}."
    if verb == "navigate":
        return f"{prefix}Opened {args.get('url', 'the page')}."
    if verb == "open":
        target = str(args.get("target", "")).strip()
        if "google.com/search" in target:
            return f"{prefix}Searching Google."
        if "youtube.com/results" in target:
            return f"{prefix}Searching YouTube."
        if target.startswith(("http://", "https://")):
            host = target.split("//", 1)[1].split("/", 1)[0].removeprefix("www.")
            return f"{prefix}Opened {host}."
        if target:
            return f"{prefix}Opened {target}."
    if verb == "scroll":
        dy = int(args.get("dy", 0))  # type: ignore[arg-type]
        direction = "up" if dy > 0 else "down"
        return f"{prefix}Scrolled {direction}."
    if verb == "press":
        combo = str(args.get("combo", "")).lower()
        friendly = {
            "ctrl+t": "Opened a new tab.",
            "ctrl+w": "Closed the tab.",
            "ctrl+tab": "Switched to the next tab.",
            "ctrl+shift+tab": "Switched to the previous tab.",
            "alt+left": "Went back.",
            "alt+right": "Went forward.",
            "ctrl+r": "Reloaded the page.",
        }.get(combo)
        if friendly:
            return f"{prefix}{friendly}"
        return f"{prefix}Pressed {combo.replace('+', ' ')}."
    if verb == "type":
        return f"{prefix}Typed your text."
    if verb == "click":
        target_name = str(args.get("target_name", "")).strip()
        if target_name:
            return f"{prefix}Clicked {target_name}."
        return f"{prefix}Clicked."

    return sanitize_for_speech(fallback_text) or "Done."
