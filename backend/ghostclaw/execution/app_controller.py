"""Permission-gated App Launcher, URL/File Opener, and Fedora Media/System Controller."""

from __future__ import annotations

import shlex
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
        "google-chrome",
        "chrome",
        "calculator",
        "gnome-calculator",
        "kcalc",
        "code",
        "codium",
        "gnome-terminal",
        "ptyxis",
        "nautilus",
        "vlc",
        "obsidian",
        "metrolist",
    }
)

APP_BINARY_ALIASES: dict[str, tuple[str, ...]] = {
    "chrome": ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"),
    "chromium": ("chromium", "chromium-browser"),
    "calculator": ("gnome-calculator", "kcalc", "galculator"),
    "metrolist": ("metrolist", "Metrolist", "metrolist-desktop"),
}

_DESKTOP_FIELD_CODES = frozenset(
    {"%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%i", "%c", "%k", "@@u", "@@"}
)


def _desktop_dirs() -> list[Path]:
    return [
        Path.home() / ".local" / "share" / "applications",
        Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
    ]


def find_desktop_app_exec(
    app_name: str, *, search_dirs: list[Path] | None = None
) -> list[str] | None:
    """Resolve an installed Linux .desktop entry's Exec command safely (no shell=True)."""
    target = app_name.strip().lower()
    if not target:
        return None
    for base in search_dirs if search_dirs is not None else _desktop_dirs():
        if not base.is_dir():
            continue
        for entry in sorted(base.glob("*.desktop")):
            stem_low = entry.stem.lower()
            try:
                content = entry.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            name_val = ""
            exec_val = ""
            in_main = False
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.startswith("["):
                    in_main = stripped == "[Desktop Entry]"
                    continue
                if not in_main:
                    continue
                if stripped.startswith("Name=") and not name_val:
                    name_val = stripped.split("=", 1)[1].strip().lower()
                elif stripped.startswith("Exec=") and not exec_val:
                    exec_val = stripped.split("=", 1)[1].strip()
            if not exec_val:
                continue
            if target == name_val or target == stem_low or target in name_val or target in stem_low:
                try:
                    tokens = shlex.split(exec_val)
                except ValueError:
                    continue
                argv = [tok for tok in tokens if tok not in _DESKTOP_FIELD_CODES]
                if argv:
                    return argv
    return None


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
        if not binary and clean_name in APP_BINARY_ALIASES:
            for candidate in APP_BINARY_ALIASES[clean_name]:
                binary = shutil.which(candidate)
                if binary:
                    break
        desktop_argv = None if binary else find_desktop_app_exec(clean_name)
        if desktop_argv is not None:
            cmd = [*desktop_argv, *(args or [])]
        else:
            cmd = [binary or clean_name, *(args or [])]
        if dry_run:
            return ControlResult(
                ok=True, command=cmd, message=f"[dry-run] Would launch {clean_name}"
            )

        if not binary and desktop_argv is None:
            raise FileNotFoundError(
                f"Application '{clean_name}' not found on PATH or in .desktop entries."
            )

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

        if dry_run:
            return ControlResult(
                ok=True, command=["startfile", resolved_target],
                message=f"[dry-run] Would open {resolved_target}",
            )

        import sys

        if sys.platform == "win32":
            import os

            os.startfile(resolved_target)  # type: ignore[attr-defined]
            return ControlResult(
                ok=True, command=["startfile", resolved_target],
                message=f"Opened {resolved_target}.",
            )

        xdg = shutil.which("xdg-open") or "xdg-open"
        cmd = [xdg, resolved_target]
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
