"""Permission-gated File Intelligence Observation Adapter."""

from __future__ import annotations

from pathlib import Path

from ghostclaw.observation.base import ObservationEvent, PermissionManager


class FileObservationAdapter:
    """Inspects explicitly user-authorized directories for recent or relevant files."""

    adapter_name = "file"

    def __init__(self, permissions: PermissionManager) -> None:
        self.permissions = permissions

    async def scan_directory(
        self,
        directory: Path,
        *,
        project_id: str | None = None,
        limit: int = 20,
    ) -> list[ObservationEvent]:
        """Scan an explicitly permitted directory and emit ObservationEvents."""
        safe_dir = await self.permissions.ensure_permitted(
            scope_type="watch_dir",
            target_path=directory,
        )
        if not safe_dir.is_dir():
            return []

        files = sorted(
            (p for p in safe_dir.iterdir() if p.is_file() and not p.name.startswith(".")),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:limit]

        events: list[ObservationEvent] = []
        for fpath in files:
            stat = fpath.stat()
            events.append(
                ObservationEvent(
                    adapter="file",
                    title=fpath.name,
                    summary=f"Observed file '{fpath.name}' ({stat.st_size} bytes) in {safe_dir}",
                    evidence_ref=str(fpath),
                    project_id=project_id,
                    metadata={"size_bytes": stat.st_size, "suffix": fpath.suffix.lower()},
                )
            )
        return events

    async def collect(self, *, project_id: str | None = None) -> list[ObservationEvent]:
        """Collect file observations across all granted 'watch_dir' scopes."""
        grants = await self.permissions.list_grants(scope_type="watch_dir", only_granted=True)
        events: list[ObservationEvent] = []
        for grant in grants:
            events.extend(
                await self.scan_directory(Path(grant.scope_value), project_id=project_id)
            )
        return events
