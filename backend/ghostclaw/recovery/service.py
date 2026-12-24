"""Persisted workflow recovery ledger preventing blind replay of non-idempotent steps."""

from __future__ import annotations

import json
from typing import Any

from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import new_id, utc_now


class RecoveryService:
    """Tracks workflow execution state, failures, bounded retries, and safe resumption."""

    def __init__(self, *, store: IntentionGraphStore) -> None:
        self.store = store

    async def start_run(
        self,
        *,
        workflow_type: str,
        title: str,
        project_id: str | None = None,
        owner_agent: str = "orchestrator",
        pending_steps: list[str] | None = None,
        is_idempotent: bool = True,
        max_retries: int = 2,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        run_id = new_id("run")
        now = utc_now().isoformat()
        await self.store.conn.execute(
            """
            INSERT INTO workflow_runs (
                id, workflow_type, title, project_id, status, owner_agent,
                last_completed_step, completed_steps_json, pending_steps_json,
                failure_reason, is_idempotent, retry_count, max_retries,
                context_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'running', ?, '', '[]', ?, '', ?, 0, ?, ?, ?, ?)
            """,
            (
                run_id,
                workflow_type,
                title.strip(),
                project_id,
                owner_agent,
                json.dumps(pending_steps or []),
                1 if is_idempotent else 0,
                max(0, max_retries),
                json.dumps(context or {}),
                now,
                now,
            ),
        )
        await self.store.conn.commit()
        return await self.get_run(run_id)  # type: ignore[return-value]

    @staticmethod
    def _decode(row: Any) -> dict[str, Any]:
        d = dict(row)
        d["completed_steps"] = json.loads(d.pop("completed_steps_json", "[]"))
        d["pending_steps"] = json.loads(d.pop("pending_steps_json", "[]"))
        d["context"] = json.loads(d.pop("context_json", "{}"))
        d["is_idempotent"] = bool(d["is_idempotent"])
        return d

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        async with self.store.conn.execute(
            "SELECT * FROM workflow_runs WHERE id = ?", (run_id,)
        ) as cur:
            row = await cur.fetchone()
        return self._decode(row) if row else None

    async def list_runs(
        self, *, status: str | None = None, limit: int = 40
    ) -> list[dict[str, Any]]:
        if status:
            sql = "SELECT * FROM workflow_runs WHERE status = ? ORDER BY updated_at DESC LIMIT ?"
            params: tuple[Any, ...] = (status, limit)
        else:
            sql = "SELECT * FROM workflow_runs ORDER BY updated_at DESC LIMIT ?"
            params = (limit,)
        async with self.store.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [self._decode(r) for r in rows]

    async def record_step_complete(self, run_id: str, step: str) -> dict[str, Any]:
        run = await self.get_run(run_id)
        if not run:
            raise KeyError(f"Workflow run not found: {run_id}")
        completed = list(run["completed_steps"])
        completed.append(step)
        pending = [s for s in run["pending_steps"] if s != step]
        await self.store.conn.execute(
            """
            UPDATE workflow_runs
            SET last_completed_step = ?, completed_steps_json = ?,
                pending_steps_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (step, json.dumps(completed), json.dumps(pending), utc_now().isoformat(), run_id),
        )
        await self.store.conn.commit()
        return await self.get_run(run_id)  # type: ignore[return-value]

    async def fail_run(self, run_id: str, *, reason: str) -> dict[str, Any]:
        await self.store.conn.execute(
            """
            UPDATE workflow_runs
            SET status = 'failed', failure_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (reason[:500], utc_now().isoformat(), run_id),
        )
        await self.store.conn.commit()
        return await self.get_run(run_id)  # type: ignore[return-value]

    async def complete_run(self, run_id: str) -> dict[str, Any]:
        await self.store.conn.execute(
            "UPDATE workflow_runs SET status = 'completed', updated_at = ? WHERE id = ?",
            (utc_now().isoformat(), run_id),
        )
        await self.store.conn.commit()
        return await self.get_run(run_id)  # type: ignore[return-value]

    async def request_resume(self, run_id: str) -> dict[str, Any]:
        """Safely prepare a failed/interrupted run for resume with idempotency & retry guards."""
        run = await self.get_run(run_id)
        if not run:
            raise KeyError(f"Workflow run not found: {run_id}")
        if not run["is_idempotent"]:
            raise PermissionError(
                f"Run '{run['title']}' contains non-idempotent actions and cannot be "
                "replayed automatically. Inspect and re-authorize manually."
            )
        if run["retry_count"] >= run["max_retries"]:
            raise RuntimeError(
                f"Retry limit reached ({run['retry_count']}/{run['max_retries']}) for "
                f"'{run['title']}'. Escalated for manual resolution."
            )
        new_count = int(run["retry_count"]) + 1
        await self.store.conn.execute(
            """
            UPDATE workflow_runs
            SET status = 'running', retry_count = ?, failure_reason = '', updated_at = ?
            WHERE id = ?
            """,
            (new_count, utc_now().isoformat(), run_id),
        )
        await self.store.conn.commit()
        return await self.get_run(run_id)  # type: ignore[return-value]

    async def dismiss_run(self, run_id: str) -> bool:
        cur = await self.store.conn.execute(
            "UPDATE workflow_runs SET status = 'dismissed', updated_at = ? WHERE id = ?",
            (utc_now().isoformat(), run_id),
        )
        await self.store.conn.commit()
        return cur.rowcount > 0
