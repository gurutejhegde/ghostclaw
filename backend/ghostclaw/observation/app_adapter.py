"""Permission-gated Application & Git Workspace Observation Adapter (Wayland-safe)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from ghostclaw.observation.base import ObservationEvent, PermissionManager


class AppObservationAdapter:
    """Inspects permitted project workspaces (git branch/status) without X11 scraping."""

    adapter_name = "app"

    def __init__(self, permissions: PermissionManager) -> None:
        self.permissions = permissions

    async def inspect_workspace(
        self,
        workspace_dir: Path,
        *,
        project_id: str | None = None,
    ) -> list[ObservationEvent]:
        """Inspect git branch and dirty status for a permitted workspace."""
        safe_dir = await self.permissions.ensure_permitted(
            scope_type="app_workspace",
            target_path=workspace_dir,
        )
        if not (safe_dir / ".git").exists():
            return []

        branch_proc = subprocess.run(
            ["git", "-C", str(safe_dir), "symbolic-ref", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if branch_proc.returncode != 0:
            branch_proc = subprocess.run(
                ["git", "-C", str(safe_dir), "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            )
        status_proc = subprocess.run(
            ["git", "-C", str(safe_dir), "status", "--short"],
            capture_output=True,
            text=True,
            check=False,
        )
        branch = branch_proc.stdout.strip() or "unknown"
        dirty_lines = [ln for ln in status_proc.stdout.splitlines() if ln.strip()]

        return [
            ObservationEvent(
                adapter="app",
                title=f"Workspace {safe_dir.name} ({branch})",
                summary=(
                    f"Git branch '{branch}' with {len(dirty_lines)} modified/untracked file(s)."
                ),
                evidence_ref=str(safe_dir),
                project_id=project_id,
                metadata={"branch": branch, "dirty_count": len(dirty_lines)},
            )
        ]

    async def collect(self, *, project_id: str | None = None) -> list[ObservationEvent]:
        """Collect workspace observations across all granted 'app_workspace' scopes."""
        grants = await self.permissions.list_grants(
            scope_type="app_workspace", only_granted=True
        )
        events: list[ObservationEvent] = []
        for grant in grants:
            events.extend(
                await self.inspect_workspace(Path(grant.scope_value), project_id=project_id)
            )
        return events
