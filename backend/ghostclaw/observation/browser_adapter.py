"""Permission-gated Browser Intelligence Observation Adapter (read-only snapshot)."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path

from ghostclaw.observation.base import ObservationEvent, PermissionManager


class BrowserObservationAdapter:
    """Reads Chrome/Firefox SQLite history from a read-only temporary snapshot."""

    adapter_name = "browser"

    def __init__(self, permissions: PermissionManager) -> None:
        self.permissions = permissions

    async def read_history_snapshot(
        self,
        history_db_path: Path,
        *,
        project_id: str | None = None,
        limit: int = 15,
    ) -> list[ObservationEvent]:
        """Copy an authorized browser history DB to a temp file and read URLs/titles."""
        safe_db = await self.permissions.ensure_permitted(
            scope_type="browser_profile",
            target_path=history_db_path,
        )
        if not safe_db.is_file():
            return []

        events: list[ObservationEvent] = []
        with tempfile.TemporaryDirectory() as tmpdir:
            snapshot = Path(tmpdir) / safe_db.name
            shutil.copy2(safe_db, snapshot)
            conn = sqlite3.connect(f"file:{snapshot}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if "urls" in tables:
                    # Chromium / Chrome History schema
                    rows = conn.execute(
                        "SELECT url, title, visit_count FROM urls "
                        "ORDER BY last_visit_time DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                elif "moz_places" in tables:
                    # Firefox places.sqlite schema
                    rows = conn.execute(
                        "SELECT url, title, visit_count FROM moz_places "
                        "ORDER BY last_visit_date DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                else:
                    rows = []

                for row in rows:
                    title = (row["title"] or row["url"] or "Untitled")[:120]
                    url = str(row["url"])
                    events.append(
                        ObservationEvent(
                            adapter="browser",
                            title=title,
                            summary=f"Visited {url} (visits: {row['visit_count']})",
                            evidence_ref=url,
                            project_id=project_id,
                            metadata={"url": url, "visit_count": row["visit_count"]},
                        )
                    )
            finally:
                conn.close()
        return events

    async def collect(self, *, project_id: str | None = None) -> list[ObservationEvent]:
        """Collect browser observations across all granted 'browser_profile' scopes."""
        grants = await self.permissions.list_grants(
            scope_type="browser_profile", only_granted=True
        )
        events: list[ObservationEvent] = []
        for grant in grants:
            events.extend(
                await self.read_history_snapshot(Path(grant.scope_value), project_id=project_id)
            )
        return events
