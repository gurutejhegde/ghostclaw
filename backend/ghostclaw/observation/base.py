"""Base contracts and SQLite-backed PermissionManager for GhostClaw observation."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus, new_id, utc_now


class ObservationEvent(BaseModel):
    """Typed observation emitted by any File, Browser, App, or Simulated adapter."""

    id: str = Field(default_factory=lambda: new_id("obs"))
    adapter: Literal["file", "browser", "app", "work_session", "simulated"]
    title: str
    summary: str
    evidence_ref: str
    epistemic_status: Literal[EpistemicStatus.OBSERVED] = EpistemicStatus.OBSERVED
    project_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime = Field(default_factory=utc_now)


class PermissionGrant(BaseModel):
    """Explicit user permission grant for an observation scope."""

    id: str
    scope_type: str
    scope_value: str
    granted: bool
    granted_at: datetime | None = None
    notes: str = ""


class PermissionManager:
    """Manages explicit user allowlists for observation and execution."""

    def __init__(self, store: IntentionGraphStore) -> None:
        self.store = store

    async def grant(
        self,
        *,
        scope_type: str,
        scope_value: str,
        notes: str = "",
    ) -> PermissionGrant:
        """Grant explicit permission for a directory, browser profile, or workspace."""
        normalized = str(Path(scope_value).expanduser().resolve())
        grant_id = f"{scope_type}:{normalized}"
        now = utc_now()
        await self.store.conn.execute(
            """
            INSERT INTO permissions (id, scope_type, scope_value, granted, granted_at, notes)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                granted = 1,
                granted_at = excluded.granted_at,
                notes = excluded.notes
            """,
            (grant_id, scope_type, normalized, now.isoformat(), notes),
        )
        await self.store.conn.commit()
        return PermissionGrant(
            id=grant_id,
            scope_type=scope_type,
            scope_value=normalized,
            granted=True,
            granted_at=now,
            notes=notes,
        )

    async def revoke(self, *, scope_type: str, scope_value: str) -> None:
        """Revoke an existing permission grant."""
        normalized = str(Path(scope_value).expanduser().resolve())
        grant_id = f"{scope_type}:{normalized}"
        await self.store.conn.execute(
            "UPDATE permissions SET granted = 0 WHERE id = ?",
            (grant_id,),
        )
        await self.store.conn.commit()

    async def list_grants(
        self, *, scope_type: str | None = None, only_granted: bool = True
    ) -> list[PermissionGrant]:
        """List configured permission entries."""
        clauses: list[str] = []
        params: list[Any] = []
        if scope_type is not None:
            clauses.append("scope_type = ?")
            params.append(scope_type)
        if only_granted:
            clauses.append("granted = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM permissions {where} ORDER BY granted_at DESC"
        async with self.store.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [
            PermissionGrant(
                id=r["id"],
                scope_type=r["scope_type"],
                scope_value=r["scope_value"],
                granted=bool(r["granted"]),
                granted_at=(
                    datetime.fromisoformat(r["granted_at"]) if r["granted_at"] else None
                ),
                notes=r["notes"],
            )
            for r in rows
        ]

    async def ensure_permitted(self, *, scope_type: str, target_path: Path) -> Path:
        """Verify target_path is within an explicitly granted scope; raise PermissionError."""
        resolved = target_path.resolve()
        grants = await self.list_grants(scope_type=scope_type, only_granted=True)
        for g in grants:
            root = Path(g.scope_value).resolve()
            if resolved == root or resolved.is_relative_to(root):
                return resolved
        raise PermissionError(
            f"Target '{resolved}' is not within any granted '{scope_type}' scope."
        )


class ObservationAdapter(Protocol):
    """Protocol implemented by all observation adapters."""

    adapter_name: str

    async def collect(self, *, project_id: str | None = None) -> list[ObservationEvent]: ...
