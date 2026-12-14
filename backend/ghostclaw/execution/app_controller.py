"""Permission-gated App Launcher, URL/File Opener, and Fedora Media/System Controller."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ghostclaw.agents.execution_agent import ensure_within_allowed_dirs

MediaAction = Literal[
    "play-pause",
    "next",
    "previous",
    "volume-up",
    "volume-down",
    "mute",
]

DEFAULT_ALLOWED_APPS: frozenset[str] = frozenset(
    {
        "firefox",
        "chromium",
        "code",
        "codium",
        "gnome-terminal",
        "ptyxis",
        "nautilus",
        "vlc",
        "obsidian",
    }
)


@dataclass
class ControlResult:
    """Result of an app or system control action."""

    ok: bool
    command: list[str]
    message: str
    stdout: str = ""


class AppController:
    """Executes allowlisted desktop app launches, xdg-open targets, and media controls."""

    def __init__(self, *, extra_allowed_apps: set[str] | None = None) -> None:
        self.allowed_apps = set(DEFAULT_ALLOWED_APPS) | (extra_allowed_apps or set())

    def open_app(
        self,
        app_name: str,
        *,
        args: list[str] | None = None,
        dry_run: bool = False,
    ) -> ControlResult:
        """Launch an allowlisted desktop application without shell=True."""
        clean_name = app_name.strip().lower()
        if clean_name not in self.allowed_apps:
            raise PermissionError(
                f"Application '{app_name}' is not in GhostClaw's allowlist."
            )

        binary = shutil.which(clean_name)
        cmd = [binary or clean_name, *(args or [])]
        if dry_run:
            return ControlResult(
                ok=True, command=cmd, message=f"[dry-run] Would launch {clean_name}"
            )

        if not binary:
            raise FileNotFoundError(f"Application binary '{clean_name}' not found on PATH.")

        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return ControlResult(ok=True, command=cmd, message=f"Launched {clean_name}.")

    def open_target(
        self,
        target: str,
        *,
        allowed_dirs: list[Path] | None = None,
        dry_run: bool = False,
    ) -> ControlResult:
        """Open an https:// URL or an explicitly permitted local file/folder via xdg-open."""
        stripped = target.strip()
        if stripped.startswith(("https://", "http://")):
            resolved_target = stripped
        else:
            safe_path = ensure_within_allowed_dirs(Path(stripped), allowed_dirs or [])
            resolved_target = str(safe_path)

        xdg = shutil.which("xdg-open") or "xdg-open"
        cmd = [xdg, resolved_target]
        if dry_run:
            return ControlResult(
                ok=True, command=cmd, message=f"[dry-run] Would open {resolved_target}"
            )

        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return ControlResult(ok=True, command=cmd, message=f"Opened {resolved_target}.")

    def media_control(self, action: MediaAction, *, dry_run: bool = False) -> ControlResult:
        """Control media playback (playerctl) or PipeWire volume (wpctl) on Fedora."""
        if action in {"play-pause", "next", "previous"}:
            tool = shutil.which("playerctl") or "playerctl"
            cmd = [tool, action]
        elif action == "volume-up":
            tool = shutil.which("wpctl") or "wpctl"
            cmd = [tool, "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"]
        elif action == "volume-down":
            tool = shutil.which("wpctl") or "wpctl"
            cmd = [tool, "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"]
        elif action == "mute":
            tool = shutil.which("wpctl") or "wpctl"
            cmd = [tool, "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]
        else:
            raise ValueError(f"Unsupported media action: {action}")

        if dry_run:
            return ControlResult(ok=True, command=cmd, message=f"[dry-run] {action}")

        if not shutil.which(cmd[0]):
            raise FileNotFoundError(f"Required system tool '{cmd[0]}' is not installed.")

        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=10)
        return ControlResult(
            ok=proc.returncode == 0,
            command=cmd,
            message=f"Media action '{action}' completed (rc={proc.returncode}).",
            stdout=proc.stdout.strip(),
        )

    def run_command(
        self,
        command: list[str],
        *,
        cwd: Path,
        allowed_dirs: list[Path],
        dry_run: bool = False,
    ) -> ControlResult:
        """Run an explicitly authorized command inside an allowed directory (no shell=True)."""
        if not command:
            raise ValueError("Command cannot be empty.")
        safe_cwd = ensure_within_allowed_dirs(cwd, allowed_dirs)
        if dry_run:
            return ControlResult(
                ok=True,
                command=command,
                message=f"[dry-run] Would run {command} in {safe_cwd}",
            )

        proc = subprocess.run(
            command,
            cwd=safe_cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return ControlResult(
            ok=proc.returncode == 0,
            command=command,
            message=f"Command exited with code {proc.returncode}.",
            stdout=proc.stdout.strip(),
        )
