"""Mature Midnight Slate & Ice Cyan Rich terminal UI for GhostClaw CLI."""

from __future__ import annotations

from rich import box
from rich.console import Console, Group
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from ghostclaw import __version__
from ghostclaw.models.epistemic import ApprovalItem, EpistemicStatus, GraphNode
from ghostclaw.observation.discovery import LocalMatch
from ghostclaw.ppi.models import WeeklyReviewReport

# Midnight Slate & Ice Cyan palette
ACCENT_CYAN = "#38bdf8"
ACCENT_ICE = "#7dd3fc"
SLATE_BORDER = "#334155"
SLATE_MUTED = "#64748b"
TEXT_PRIMARY = "#e2e8f0"

EPISTEMIC_COLORS: dict[EpistemicStatus, str] = {
    EpistemicStatus.CONFIRMED: "#34d399",
    EpistemicStatus.OBSERVED: "#38bdf8",
    EpistemicStatus.AGENT_REPORTED: "#a78bfa",
    EpistemicStatus.HYPOTHESIS: "#fbbf24",
    EpistemicStatus.UNKNOWN: "#f87171",
}

CAT_POSES: dict[str, tuple[str, ...]] = {
    "awake": (
        "   /\\_/\\   ",
        "  ( o.o )  ",
        "  (> ^ <)  ",
        "  /|   |\\  ",
        " (_|___|_ )",
    ),
    "thinking": (
        "   /\\_/\\   ",
        "  ( -.- )  ",
        "  (> ~ <)  ",
        "  /|   |\\  ",
        " (_|___|_ )",
    ),
    "alert": (
        "   /\\_/\\ ! ",
        "  ( O.O )  ",
        "  (> ^ <)  ",
        "  /|   |\\  ",
        " (_|___|_ )",
    ),
    "sleeping": (
        "   /\\_/\\  z",
        "  ( u.u )  ",
        "  (> - <)  ",
        "  /|   |\\  ",
        " (_|___|_ )",
    ),
}

WORDMARK_LINES: tuple[str, ...] = (
    "█▀▀ █ █ █▀█ █▀▀ ▀█▀ █▀▀ █   █▀█ █ █",
    "█▄█ █▀█ █ █ ▀▀█  █  █   █   █▀█ █▄█",
    "▀▀▀ ▀ ▀ ▀▀▀ ▀▀▀  ▀  ▀▀▀ ▀▀▀ ▀ ▀ ▀ ▀",
)

SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/help", "Show all GhostClaw commands and shortcuts"),
    ("/status", "Inspect LLM, scope, mode, Kairo, and approvals"),
    ("/discover", "Find related local files, workspaces, and tools"),
    ("/onboard", "Record a confirmed goal + match local resources"),
    ("/plan", "Turn scattered thoughts into structured next steps"),
    ("/connect", "Link related ideas across projects"),
    ("/reason", "Critique a plan, decision, or assumption"),
    ("/recover", "Summarize your latest work session"),
    ("/resume", "Resume a saved conversation (↑/↓ + Enter)"),
    ("/new", "Start a fresh conversation thread"),
    ("/review", "Weekly PPI behavioural & habit review"),
    ("/track", "Log work activity (/track 45 coding Built CLI)"),
    ("/feedback", "Rate or comment on PPI advice"),
    ("/read", "Deep-read a web article or docs URL"),
    ("/note", "Queue a Markdown note in ~/Notes/GhostClaw"),
    ("/open", "Queue an app, URL, or file launch"),
    ("/media", "Queue media/volume control"),
    ("/run", "Queue an allowlisted manifest command"),
    ("/approvals", "Review and act on pending approvals"),
    ("/approve", "Approve a specific pending action"),
    ("/audit", "Inspect recent execution audit log"),
    ("/pause", "Pause all automated executions (kill switch)"),
    ("/resume", "Resume approved executions"),
    ("/mode", "Switch cognitive routing mode"),
    ("/project", "Switch active project scope"),
    ("/voice", "Run a Kairo voice turn"),
    ("/clear", "Clear terminal and redraw GhostClaw header"),
    ("/exit", "Exit GhostClaw CLI"),
]


def make_console() -> Console:
    """Create a Console bound to current sys.stdout (compatible with pytest capsys)."""
    return Console(highlight=False)


def agent_route_for_turn(mode: str, text: str) -> str:
    """Return a concise, truthful cognitive route label for the live thinking indicator."""
    lower = text.lower()
    if mode == "onboard":
        return "Orchestrator → IntentDiscovery → MemoryAgent"
    if mode == "reason":
        return "Orchestrator → MemoryAgent → ReasoningPartner"
    if mode == "recover":
        return "Orchestrator → MemoryAgent → ContextRecovery"
    if mode == "proactive":
        return "Orchestrator → ProactiveIntelligence → MemoryAgent"
    if any(k in lower for k in ("open ", "launch ", "note ", "pause", "resume", "volume")):
        return "Orchestrator → MemoryAgent → ExecutionGate"
    return "Orchestrator → MemoryAgent → ReasoningPartner"


def _build_left_hero(cat_mood: str) -> Group:
    """Build the bold GHOSTCLAW wordmark + sculpted GhostCat block."""
    cat = CAT_POSES.get(cat_mood, CAT_POSES["awake"])
    header = Text()
    for line in WORDMARK_LINES:
        header.append(line + "\n", style=f"bold {ACCENT_CYAN}")
    header.append("GhostClaw", style=f"bold {TEXT_PRIMARY}")
    header.append(f"  v{__version__}", style=SLATE_MUTED)
    header.append("  ·  Personal Cognitive Agent", style=SLATE_MUTED)

    art_grid = Table.grid(padding=(0, 2))
    art_grid.add_column(no_wrap=True)
    art_grid.add_column()

    cat_text = Text()
    for idx, row in enumerate(cat):
        style = f"bold {ACCENT_ICE}" if idx < 3 else ACCENT_CYAN
        cat_text.append(row + ("\n" if idx < len(cat) - 1 else ""), style=style)

    meta_text = Text()
    meta_text.append("Local-first memory & execution\n", style=TEXT_PRIMARY)
    meta_text.append("SQLite Intention Graph · FTS5\n", style=SLATE_MUTED)
    meta_text.append("Epistemic status on every claim\n", style=SLATE_MUTED)
    meta_text.append("Explicit approval for actions", style=SLATE_MUTED)

    art_grid.add_row(cat_text, meta_text)
    return Group(header, Text(""), art_grid)


def _build_right_hero(
    *,
    provider: str,
    project_id: str,
    mode: str,
    pending_approvals: int,
    kairo_ready: bool,
    recent_nodes: list[GraphNode] | None,
) -> Group:
    """Build the right-hand session context, recent memory, and quick-start block."""
    info = Table.grid(padding=(0, 2))
    info.add_column(style=SLATE_MUTED, no_wrap=True)
    info.add_column(style=TEXT_PRIMARY)
    info.add_row("Project", f"[bold {ACCENT_ICE}]{project_id}[/]")
    info.add_row("Provider", provider)
    info.add_row("Mode", f"[{ACCENT_CYAN}]{mode}[/]")
    approvals_label = (
        f"[bold #fbbf24]{pending_approvals} pending[/]"
        if pending_approvals > 0
        else "[#34d399]0 pending[/]"
    )
    info.add_row("Approvals", approvals_label)
    info.add_row(
        "Kairo Voice",
        "[#34d399]ready[/]" if kairo_ready else f"[{SLATE_MUTED}]offline[/]",
    )

    mem_header = Text("\nRecent Intention Graph\n", style=f"bold {ACCENT_ICE}")
    mem_body = Text()
    nodes = recent_nodes or []
    if not nodes:
        mem_body.append("No saved nodes in this scope yet.\n", style=SLATE_MUTED)
        mem_body.append("Try /onboard <goal> or /discover <topic>", style=SLATE_MUTED)
    else:
        for n in nodes[:3]:
            color = EPISTEMIC_COLORS.get(n.epistemic_status, "#fbbf24")
            title = n.title if len(n.title) <= 36 else n.title[:33] + "..."
            mem_body.append("• ", style=SLATE_MUTED)
            mem_body.append(f"[{n.epistemic_status.value}] ", style=f"bold {color}")
            mem_body.append(f"{title}\n", style=TEXT_PRIMARY)

    tips = Text("\nTips: ", style=f"bold {SLATE_MUTED}")
    tips.append("/help", style=f"bold {ACCENT_CYAN}")
    tips.append(" commands · ", style=SLATE_MUTED)
    tips.append("↑/↓", style=f"bold {TEXT_PRIMARY}")
    tips.append(" history · ", style=SLATE_MUTED)
    tips.append("Ctrl+L", style=f"bold {TEXT_PRIMARY}")
    tips.append(" clear", style=SLATE_MUTED)

    return Group(info, mem_header, mem_body, tips)


def render_banner(
    console: Console,
    *,
    provider: str,
    project_id: str,
    mode: str,
    pending_approvals: int = 0,
    cat_mood: str = "awake",
    kairo_ready: bool = False,
    recent_nodes: list[GraphNode] | None = None,
) -> None:
    """Render a clean, open AGY-style GhostClaw hero with sculpted GhostCat."""
    from pathlib import Path

    cat = CAT_POSES.get(cat_mood, CAT_POSES["awake"])
    cat_block = Text()
    for idx, row in enumerate(cat):
        style = f"bold {ACCENT_CYAN}" if idx < 2 else ACCENT_ICE
        cat_block.append(row + ("\n" if idx < len(cat) - 1 else ""), style=style)

    cwd = str(Path.cwd()).replace(str(Path.home()), "~")
    approvals_str = (
        f"[bold #fbbf24]{pending_approvals} pending[/]"
        if pending_approvals > 0
        else f"[{SLATE_MUTED}]0 pending[/]"
    )
    kairo_str = "[#34d399]kairo ready[/]" if kairo_ready else f"[{SLATE_MUTED}]kairo off[/]"

    info_lines = [
        f"[bold {ACCENT_CYAN}]GhostClaw CLI[/] [dim]v{__version__}[/]",
        (
            f"[{TEXT_PRIMARY}]{provider}[/] [{SLATE_MUTED}]·[/] "
            f"[{ACCENT_ICE}]{project_id}[/] [{SLATE_MUTED}]·[/] [{ACCENT_CYAN}]{mode}[/]"
        ),
        f"{kairo_str} [{SLATE_MUTED}]·[/] {approvals_str}",
        f"[{SLATE_MUTED}]{cwd}[/]",
    ]

    hero = Table.grid(padding=(0, 3))
    hero.add_column(no_wrap=True)
    hero.add_column()
    hero.add_row(cat_block, "\n".join(info_lines))

    console.print()
    console.print(hero)

    nodes = recent_nodes or []
    if pending_approvals > 0:
        console.print(
            f"\n[bold #fbbf24]│[/] {pending_approvals} action(s) awaiting approval — "
            f"run [bold]/approvals[/] to review with ↑/↓."
        )
    elif nodes:
        latest = nodes[0].title if len(nodes[0].title) <= 54 else nodes[0].title[:51] + "..."
        console.print(
            f"\n[{ACCENT_CYAN}]│[/] [{SLATE_MUTED}]Latest memory:[/] [{TEXT_PRIMARY}]{latest}[/]"
        )
    else:
        console.print(
            f"\n[{ACCENT_CYAN}]│[/] [{SLATE_MUTED}]Type [bold]/[/bold] for commands, "
            f"[bold]/onboard <goal>[/bold] to start, or [bold]Alt+V[/bold] for voice.[/]"
        )
    console.print()


def render_reply(
    console: Console,
    *,
    reply: str,
    epistemic_status: EpistemicStatus,
    clarifications: list[str] | None = None,
    approval_ids: list[str] | None = None,
    route_label: str | None = None,
) -> None:
    """Render an assistant response with epistemic badge, route trace, and Markdown."""
    color = EPISTEMIC_COLORS.get(epistemic_status, "#fbbf24")
    header = Text()
    header.append("◆ ", style=f"bold {ACCENT_CYAN}")
    header.append("GhostClaw ", style=f"bold {TEXT_PRIMARY}")
    header.append(f"[{epistemic_status.value}]", style=f"bold {color}")
    if route_label:
        header.append(f"  ·  {route_label}", style=SLATE_MUTED)

    console.print()
    console.print(header)
    console.print(Markdown(reply))

    if clarifications:
        console.print(
            f"  [bold #fbbf24]clarify:[/bold #fbbf24] {' | '.join(clarifications)}"
        )
    if approval_ids:
        console.print(
            f"  [bold #f87171]approval queued:[/bold #f87171] {approval_ids[0]}"
        )


def render_nodes_table(console: Console, nodes: list[GraphNode], project_id: str) -> None:
    """Render Intention Graph nodes in a clean hairline table."""
    if not nodes:
        console.print(f"[graph] No nodes for project '{project_id}'.", style="dim", markup=False)
        return

    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.add_column("Status", style="bold")
    table.add_column("Type", style=SLATE_MUTED)
    table.add_column("Title")
    table.add_column("ID", style=SLATE_MUTED)
    for n in nodes:
        color = EPISTEMIC_COLORS.get(n.epistemic_status, "white")
        table.add_row(
            f"[{color}]{n.epistemic_status.value}[/{color}]",
            n.node_type.value,
            n.title,
            n.id,
        )
    console.print(table)


def render_approvals_table(console: Console, items: list[ApprovalItem]) -> None:
    """Render pending approvals."""
    if not items:
        console.print("[approvals] No pending approvals.", style="dim", markup=False)
        return

    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.add_column("ID", style="bold #fbbf24")
    table.add_column("Summary")
    table.add_column("Proposed By", style=SLATE_MUTED)
    for item in items:
        table.add_row(item.id, item.summary, item.proposed_by)
    console.print(table)


def render_discover_table(
    console: Console, matches: list[LocalMatch], topic: str
) -> None:
    """Render locally discovered resources."""
    if not matches:
        console.print(f"[discover] No local matches for '{topic}'.", style="dim", markup=False)
        return

    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.add_column("Source", style=ACCENT_CYAN)
    table.add_column("Match", style="bold")
    table.add_column("Location", style=SLATE_MUTED)
    for m in matches:
        table.add_row(m.source_type, m.title, m.location)
    console.print(table)


def render_review(console: Console, review: WeeklyReviewReport) -> None:
    """Render a compact Weekly PPI Review."""
    console.print()
    console.print(
        f"[bold {ACCENT_CYAN}]Weekly Review ({review.window_days}d)[/] · "
        f"[bold]{review.total_minutes}m[/bold] tracked · "
        f"[{EPISTEMIC_COLORS.get(review.epistemic_status, '#fbbf24')}]"
        f"{review.epistemic_status.value}[/]"
    )
    console.print(Markdown(review.narrative_summary))
    if review.clarification_questions:
        console.print(
            f"  [bold #fbbf24]clarify:[/] {' | '.join(review.clarification_questions)}"
        )


def render_help(console: Console) -> None:
    """Render compact slash-command reference."""
    table = Table(box=box.SIMPLE, show_header=False, pad_edge=False)
    table.add_column("Command", style=f"bold {ACCENT_CYAN}", no_wrap=True)
    table.add_column("Description", style=SLATE_MUTED)
    for cmd, desc in SLASH_COMMANDS:
        table.add_row(cmd, desc)
    console.print(table)
