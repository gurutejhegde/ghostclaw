"""Allowlisted CommandManifest and safe NotesManager (~/Notes/GhostClaw)."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ghostclaw.agents.execution_agent import ensure_within_allowed_dirs

DEFAULT_COMMANDS: dict[str, dict[str, object]] = {
    "git_status": {
        "argv": ["git", "status", "--short"],
        "description": "Show git status in the active project directory",
    },
    "disk_free": {
        "argv": ["df", "-h"],
        "description": "Show local filesystem disk usage",
    },
    "uptime": {
        "argv": ["uptime"],
        "description": "Show system uptime and load average",
    },
}


@dataclass
class ManifestResult:
    ok: bool
    name: str
    command: list[str]
    stdout: str
    stderr: str
    returncode: int


class CommandManifest:
    """Loads and executes explicitly allowlisted command templates from commands.json."""

    def __init__(self, manifest_path: Path) -> None:
        self.manifest_path = manifest_path

    def load_commands(self) -> dict[str, dict[str, object]]:
        """Load manifest JSON, falling back to safe built-in read-only defaults."""
        commands = dict(DEFAULT_COMMANDS)
        if self.manifest_path.is_file():
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for name, spec in raw.items():
                    if isinstance(spec, dict) and isinstance(spec.get("argv"), list):
                        commands[str(name)] = spec
        return commands

    def ensure_default_manifest(self) -> Path:
        """Write default commands.json if it does not exist yet."""
        if not self.manifest_path.exists():
            self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
            self.manifest_path.write_text(
                json.dumps(DEFAULT_COMMANDS, indent=2) + "\n", encoding="utf-8"
            )
        return self.manifest_path

    def run(
        self,
        command_name: str,
        *,
        cwd: Path | None = None,
        allowed_dirs: list[Path] | None = None,
        dry_run: bool = False,
    ) -> ManifestResult:
        """Execute a named command from the manifest (never shell=True)."""
        commands = self.load_commands()
        if command_name not in commands:
            raise PermissionError(
                f"Command '{command_name}' is not in {self.manifest_path}."
            )
        argv = [str(part) for part in commands[command_name]["argv"]]  # type: ignore[index]
        if not argv:
            raise ValueError(f"Manifest entry '{command_name}' has empty argv.")

        safe_cwd: Path | None = None
        if cwd is not None:
            safe_cwd = ensure_within_allowed_dirs(cwd, allowed_dirs or [])

        if dry_run:
            return ManifestResult(
                ok=True,
                name=command_name,
                command=argv,
                stdout=f"[dry-run] Would run {argv}",
                stderr="",
                returncode=0,
            )

        proc = subprocess.run(
            argv,
            cwd=safe_cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return ManifestResult(
            ok=proc.returncode == 0,
            name=command_name,
            command=argv,
            stdout=proc.stdout.strip(),
            stderr=proc.stderr.strip(),
            returncode=proc.returncode,
        )


class NotesManager:
    """Manages Markdown notes strictly inside notes_dir (~/Notes/GhostClaw)."""

    def __init__(self, notes_dir: Path) -> None:
        self.notes_dir = notes_dir

    @staticmethod
    def slugify(title: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", title.strip().lower()).strip("-")
        return slug[:60] or "note"

    def _safe_note_path(self, filename: str) -> Path:
        if filename.startswith(".") or "/" in filename or "\\" in filename or ".." in filename:
            raise PermissionError(f"Invalid note filename: '{filename}'")
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        target = self.notes_dir / filename
        return ensure_within_allowed_dirs(target, [self.notes_dir])

    def write_note(self, *, title: str, content: str, append: bool = False) -> Path:
        """Create or append a Markdown note safely inside notes_dir."""
        filename = f"{self.slugify(title)}.md"
        safe_path = self._safe_note_path(filename)
        if append and safe_path.exists():
            existing = safe_path.read_text(encoding="utf-8")
            safe_path.write_text(f"{existing.rstrip()}\n\n{content.strip()}\n", encoding="utf-8")
        else:
            safe_path.write_text(f"# {title.strip()}\n\n{content.strip()}\n", encoding="utf-8")
        return safe_path

    def list_notes(self) -> list[Path]:
        """List Markdown notes inside notes_dir."""
        if not self.notes_dir.is_dir():
            return []
        return sorted(
            (p for p in self.notes_dir.iterdir() if p.is_file() and p.suffix == ".md"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
