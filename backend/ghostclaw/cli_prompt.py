"""Interactive prompt_toolkit input bar, slash autocomplete, and inline choice selector."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import HTML, AnyFormattedText
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style

from ghostclaw.cli_ui import SLASH_COMMANDS

MIDNIGHT_STYLE = Style.from_dict(
    {
        "prompt-border": "#334155",
        "prompt-arrow": "bold #38bdf8",
        "prompt-scope": "#7dd3fc",
        "bottom-toolbar": "bg:default #64748b",
        "toolbar-rule": "bg:default #334155",
        "toolbar-key": "bg:default bold #38bdf8",
        "toolbar-warn": "bg:default bold #fbbf24",
        "toolbar-ok": "bg:default #34d399",
        "toolbar-mode": "bg:default #fb923c",
        "completion-menu": "bg:default #94a3b8",
        "completion-menu.completion": "bg:default #cbd5e1",
        "completion-menu.completion.current": "bg:default bold #38bdf8",
        "completion-menu.meta.completion": "bg:default #64748b",
        "completion-menu.meta.completion.current": "bg:default #94a3b8",
        "scrollbar.background": "bg:default",
        "scrollbar.button": "bg:#334155",
    }
)


@dataclass(frozen=True)
class ChoiceOption:
    """Single selectable option in an inline arrow-key picker."""

    value: str
    label: str
    hint: str = ""


class SlashCompleter(Completer):
    """Autocomplete `/` commands with descriptions, like Claude Code and AGY."""

    def __init__(self, commands: list[tuple[str, str]] | None = None) -> None:
        self.commands = commands or SLASH_COMMANDS

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        text = document.text_before_cursor.lstrip()
        if not text.startswith("/") or " " in text:
            return
        prefix = text.lower()
        for cmd, desc in self.commands:
            if cmd.lower().startswith(prefix):
                yield Completion(
                    cmd,
                    start_position=-len(text),
                    display=cmd,
                    display_meta=desc,
                )


def is_interactive_tty() -> bool:
    """Return True only when both stdin and stdout are attached to a real terminal."""
    return bool(sys.stdin.isatty() and sys.stdout.isatty())


def build_prompt_session(
    *,
    history_path: Path | None = None,
    on_clear: Callable[[], None] | None = None,
) -> PromptSession[str]:
    """Create a Midnight Slate PromptSession with `/` completion, history, and shortcuts."""
    history = (
        FileHistory(str(history_path))
        if history_path is not None
        else InMemoryHistory()
    )
    kb = KeyBindings()

    @kb.add("c-l")
    def _clear_screen(event) -> None:
        event.app.renderer.clear()
        if on_clear is not None:
            on_clear()

    @kb.add("escape", "enter")
    def _insert_newline(event) -> None:
        event.current_buffer.insert_text("\n")

    @kb.add("escape", "v")
    def _quick_voice(event) -> None:
        event.current_buffer.text = "/voice"
        event.current_buffer.validate_and_handle()

    return PromptSession(
        history=history,
        completer=SlashCompleter(),
        complete_while_typing=True,
        reserve_space_for_menu=7,
        style=MIDNIGHT_STYLE,
        key_bindings=kb,
        multiline=False,
    )


def format_prompt_message(project_id: str) -> AnyFormattedText:
    """Render AGY-style top hairline rule above the `❯` prompt."""
    width = max(40, shutil.get_terminal_size((80, 24)).columns)
    rule = "─" * width
    return HTML(
        f"<prompt-border>{rule}</prompt-border>\n"
        f"<prompt-arrow>❯</prompt-arrow> "
    )


def format_bottom_toolbar(
    *,
    provider: str,
    project_id: str,
    mode: str,
    pending_approvals: int,
    kairo_ready: bool,
) -> AnyFormattedText:
    """Render the bottom hairline rule + transparent status line (no solid highlight)."""
    width = max(40, shutil.get_terminal_size((80, 24)).columns)
    rule = "─" * width
    left_plain = "Tab complete · Alt+V voice · Ctrl+L clear"
    right_plain = f"{mode} · {provider} · {project_id} · {pending_approvals} pending"
    if kairo_ready:
        right_plain += " · kairo"
    gap = max(2, width - len(left_plain) - len(right_plain) - 2)
    spaces = " " * gap
    approvals_html = (
        f"<toolbar-warn>{pending_approvals} pending</toolbar-warn>"
        if pending_approvals > 0
        else "0 pending"
    )
    kairo_html = " · <toolbar-ok>kairo</toolbar-ok>" if kairo_ready else ""
    return HTML(
        f"<toolbar-rule>{rule}</toolbar-rule>\n"
        f" {left_plain}{spaces}"
        f"<toolbar-mode>{mode}</toolbar-mode> · {provider} · "
        f"{project_id} · {approvals_html}{kairo_html} "
    )


async def interactive_choose(
    title: str,
    options: list[ChoiceOption],
    *,
    default_index: int = 0,
) -> str | None:
    """Inline ↑/↓ + Enter selector (returns selected value or None on Esc/non-TTY)."""
    if not options or not is_interactive_tty():
        return None

    idx = max(0, min(default_index, len(options) - 1))
    result: dict[str, str | None] = {"value": None}

    def _render() -> list[tuple[str, str]]:
        tokens: list[tuple[str, str]] = [
            ("bold #38bdf8", f"  {title}"),
            ("#64748b", "  (↑/↓ move · Enter confirm · Esc skip)\n"),
        ]
        for i, opt in enumerate(options):
            if i == idx:
                tokens.append(("bold #38bdf8", f"  ❯ {opt.label}"))
                if opt.hint:
                    tokens.append(("#94a3b8", f"  — {opt.hint}"))
                tokens.append(("", "\n"))
            else:
                tokens.append(("#cbd5e1", f"    {opt.label}"))
                if opt.hint:
                    tokens.append(("#64748b", f"  — {opt.hint}"))
                tokens.append(("", "\n"))
        return tokens

    kb = KeyBindings()

    @kb.add("up")
    @kb.add("k")
    def _up(event) -> None:
        nonlocal idx
        idx = (idx - 1) % len(options)
        event.app.invalidate()

    @kb.add("down")
    @kb.add("j")
    def _down(event) -> None:
        nonlocal idx
        idx = (idx + 1) % len(options)
        event.app.invalidate()

    @kb.add("enter")
    def _confirm(event) -> None:
        result["value"] = options[idx].value
        event.app.exit()

    @kb.add("escape")
    @kb.add("c-c")
    def _cancel(event) -> None:
        result["value"] = None
        event.app.exit()

    app: Application[None] = Application(
        layout=Layout(Window(content=FormattedTextControl(_render), dont_extend_height=True)),
        key_bindings=kb,
        full_screen=False,
        mouse_support=False,
    )
    await app.run_async()
    return result["value"]
