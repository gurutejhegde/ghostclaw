"""Safety gate for Ghosty computer-use commands."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ghostclaw.ghosty.commands import GhostyCommand

SafetyDecision = Literal["allow", "confirm", "deny"]


@dataclass(frozen=True)
class SafetyVerdict:
    """Result of evaluating a GhostyCommand against safety rules."""

    decision: SafetyDecision
    reason: str


# Hard-deny patterns for dangerous shell / destructive commands when typing or opening
_HARD_DENY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\brm\s+-[a-z]*r[a-z]*f\b|\brm\s+-rf\s+[/~]", re.I),
        "Destructive recursive delete blocked",
    ),
    (
        re.compile(r"\b(?:curl|wget)\b[^|;\n]*\|\s*(?:env\b[^|;\n]*\s+)?(?:ba|z|da)?sh\b", re.I),
        "Piped remote script execution blocked",
    ),
    (re.compile(r"\bsudo\s+", re.I), "Privilege escalation (`sudo`) blocked"),
    (
        re.compile(r"\b(?:mkfs|fdisk|parted|dd\s+if=)\b", re.I),
        "Disk/partition modification command blocked",
    ),
    (re.compile(r":\(\)\s*\{\s*:\|\:&\s*\};:", re.I), "Fork bomb pattern blocked"),
    (re.compile(r"\bchmod\s+777\b", re.I), "Unsafe world-writable chmod blocked"),
)

# Key combinations that close apps/windows/tabs or delete items always require confirmation
_ALWAYS_CONFIRM_COMBOS: frozenset[str] = frozenset(
    {
        "ctrl+q",
        "ctrl+w",
        "alt+f4",
        "shift+delete",
        "ctrl+shift+delete",
        "super+q",
    }
)


def assess_command_safety(
    cmd: GhostyCommand,
    *,
    mode: Literal["dry_run", "guide", "live"] = "dry_run",
) -> SafetyVerdict:
    """Evaluate a GhostyCommand for hard-deny, always-confirm, or allow."""
    text_fields: list[str] = []
    if cmd.verb == "type":
        text_fields.append(str(cmd.args.get("text", "")))
    elif cmd.verb == "open":
        text_fields.append(str(cmd.args.get("target", "")))

    for field_text in text_fields:
        for pattern, reason in _HARD_DENY_PATTERNS:
            if pattern.search(field_text):
                return SafetyVerdict("deny", reason)

    if mode == "guide":
        if cmd.is_mutating:
            return SafetyVerdict(
                "deny", "Guide mode explains only and never executes mutating actions"
            )
        return SafetyVerdict("allow", "Non-mutating guide action")

    if cmd.verb == "press":
        combo = str(cmd.args.get("combo", "")).lower()
        if combo in _ALWAYS_CONFIRM_COMBOS:
            return SafetyVerdict(
                "confirm", f"Shortcut `{combo}` closes or deletes; confirmation required"
            )

    if cmd.verb == "type":
        typed = str(cmd.args.get("text", ""))
        if "\n" in typed or "\r" in typed:
            return SafetyVerdict(
                "confirm", "Multi-line text contains Return/Enter; confirmation required"
            )

    if mode == "dry_run":
        return SafetyVerdict("allow", "Dry-run preview (no OS input injected)")

    # In live mode, destructive combos and multi-line text were already flagged above;
    # explicit user-issued navigation, search, open, and single-line actions run directly.
    return SafetyVerdict("allow", "Authorized Ghosty live action")
