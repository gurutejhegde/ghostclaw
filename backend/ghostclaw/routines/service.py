"""Routines, timezone-aware deduplicated reminders, and real-data Daily Overview."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus, LifecycleState, NodeType, new_id, utc_now


class RoutineService:
    """Manages recurring routines, completion logs, reminders, and daily continuity."""

    def __init__(self, *, store: IntentionGraphStore) -> None:
        self.store = store

    async def create_routine(
        self,
        *,
        name: str,
        category: str = "custom",
        tasks: list[str] | None = None,
        time_preference: str = "",
        recurrence: str = "daily",
        priority: str = "medium",
        estimated_minutes: int = 30,
        notes: str = "",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        rid = new_id("rtn")
        now = utc_now().isoformat()
        clean_tasks = [t.strip() for t in (tasks or []) if t.strip()]
        await self.store.conn.execute(
            """
            INSERT INTO routines (
                id, name, category, tasks_json, time_preference, recurrence,
                priority, estimated_minutes, notes, paused, project_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                rid,
                name.strip(),
                category.strip().lower() or "custom",
                json.dumps(clean_tasks),
                time_preference.strip(),
                recurrence.strip().lower() or "daily",
                priority.strip().lower() or "medium",
                max(1, estimated_minutes),
                notes.strip(),
                project_id,
                now,
                now,
            ),
        )
        await self.store.conn.commit()
        return await self.get_routine(rid)  # type: ignore[return-value]

    async def get_routine(self, routine_id: str) -> dict[str, Any] | None:
        async with self.store.conn.execute(
            "SELECT * FROM routines WHERE id = ?", (routine_id,)
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["tasks"] = json.loads(d.pop("tasks_json", "[]"))
        d["paused"] = bool(d["paused"])
        return d

    async def list_routines(self, *, include_paused: bool = True) -> list[dict[str, Any]]:
        sql = (
            "SELECT * FROM routines ORDER BY paused ASC, created_at ASC"
            if include_paused
            else "SELECT * FROM routines WHERE paused = 0 ORDER BY created_at ASC"
        )
        async with self.store.conn.execute(sql) as cur:
            rows = await cur.fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["tasks"] = json.loads(d.pop("tasks_json", "[]"))
            d["paused"] = bool(d["paused"])
            out.append(d)
        return out

    async def set_paused(self, routine_id: str, paused: bool) -> bool:
        cur = await self.store.conn.execute(
            "UPDATE routines SET paused = ?, updated_at = ? WHERE id = ?",
            (1 if paused else 0, utc_now().isoformat(), routine_id),
        )
        await self.store.conn.commit()
        return cur.rowcount > 0

    async def delete_routine(self, routine_id: str) -> bool:
        cur = await self.store.conn.execute(
            "DELETE FROM routines WHERE id = ?", (routine_id,)
        )
        await self.store.conn.commit()
        return cur.rowcount > 0

    async def complete_routine(
        self,
        routine_id: str,
        *,
        completed_tasks: list[str] | None = None,
        notes: str = "",
        completed_date: str | None = None,
    ) -> dict[str, Any]:
        cid = new_id("rcmp")
        day = completed_date or datetime.now(UTC).date().isoformat()
        now = utc_now().isoformat()
        await self.store.conn.execute(
            """
            INSERT INTO routine_completions (
                id, routine_id, completed_date, completed_tasks_json, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cid, routine_id, day, json.dumps(completed_tasks or []), notes.strip(), now),
        )
        await self.store.conn.commit()
        return {
            "id": cid,
            "routine_id": routine_id,
            "completed_date": day,
            "completed_tasks": completed_tasks or [],
            "notes": notes.strip(),
            "created_at": now,
        }

    async def create_reminder(
        self,
        *,
        title: str,
        due_at: str,
        timezone: str = "UTC",
        recurrence: str = "once",
        linked_routine_id: str | None = None,
        linked_task: str | None = None,
    ) -> dict[str, Any]:
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, KeyError):
            timezone = "UTC"
        # Validate ISO timestamp
        parsed_due = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
        if parsed_due.tzinfo is None:
            parsed_due = parsed_due.replace(tzinfo=ZoneInfo(timezone))
        due_utc = parsed_due.astimezone(UTC).isoformat()

        rem_id = new_id("rem")
        now = utc_now().isoformat()
        await self.store.conn.execute(
            """
            INSERT INTO reminders (
                id, title, due_at, timezone, recurrence, linked_routine_id,
                linked_task, enabled, last_fired_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, NULL, ?)
            """,
            (
                rem_id,
                title.strip(),
                due_utc,
                timezone,
                recurrence.strip().lower() or "once",
                linked_routine_id,
                linked_task,
                now,
            ),
        )
        await self.store.conn.commit()
        return {
            "id": rem_id,
            "title": title.strip(),
            "due_at": due_utc,
            "timezone": timezone,
            "recurrence": recurrence.strip().lower() or "once",
            "linked_routine_id": linked_routine_id,
            "linked_task": linked_task,
            "enabled": True,
            "last_fired_at": None,
            "created_at": now,
        }

    async def list_reminders(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = (
            "SELECT * FROM reminders WHERE enabled = 1 ORDER BY due_at ASC"
            if enabled_only
            else "SELECT * FROM reminders ORDER BY enabled DESC, due_at ASC"
        )
        async with self.store.conn.execute(sql) as cur:
            rows = await cur.fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["enabled"] = bool(d["enabled"])
            out.append(d)
        return out

    async def check_and_fire_due_reminders(
        self, *, now: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Return due reminders once without duplicate firing; advance recurring ones."""
        current = (now or utc_now()).astimezone(UTC)
        current_iso = current.isoformat()
        rows = await self.list_reminders(enabled_only=True)
        fired: list[dict[str, Any]] = []

        for rem in rows:
            due = datetime.fromisoformat(str(rem["due_at"]).replace("Z", "+00:00"))
            if due.tzinfo is None:
                due = due.replace(tzinfo=UTC)
            if due > current:
                continue
            if rem["last_fired_at"] == rem["due_at"]:
                continue

            fired.append(rem)
            rec = str(rem["recurrence"])
            if rec == "daily":
                next_due = (due + timedelta(days=1)).isoformat()
                await self.store.conn.execute(
                    "UPDATE reminders SET due_at = ?, last_fired_at = ? WHERE id = ?",
                    (next_due, current_iso, rem["id"]),
                )
            elif rec == "weekly":
                next_due = (due + timedelta(days=7)).isoformat()
                await self.store.conn.execute(
                    "UPDATE reminders SET due_at = ?, last_fired_at = ? WHERE id = ?",
                    (next_due, current_iso, rem["id"]),
                )
            else:
                await self.store.conn.execute(
                    "UPDATE reminders SET enabled = 0, last_fired_at = ? WHERE id = ?",
                    (current_iso, rem["id"]),
                )
        if fired:
            await self.store.conn.commit()
        return fired

    async def daily_overview(self, *, project_id: str | None = None) -> dict[str, Any]:
        """Build a real-data daily overview from routines, reminders, graph, and checkpoints."""
        today = datetime.now(UTC).date().isoformat()
        routines = await self.list_routines(include_paused=False)
        async with self.store.conn.execute(
            "SELECT routine_id FROM routine_completions WHERE completed_date = ?",
            (today,),
        ) as cur:
            done_today = {r[0] for r in await cur.fetchall()}

        enriched_routines = [
            {**r, "completed_today": r["id"] in done_today} for r in routines
        ]
        reminders = await self.list_reminders(enabled_only=True)
        latest_session = await self.store.get_latest_work_session(project_id=project_id)

        nodes = await self.store.list_nodes(project_id=project_id, limit=100)
        active_tasks = [
            {"id": n.id, "title": n.title, "status": n.epistemic_status.value}
            for n in nodes
            if n.node_type in {NodeType.NEXT_ACTION, NodeType.COMMITMENT}
            and n.lifecycle_state == LifecycleState.ACTIVE
        ][:10]
        recent_projects = [
            {"id": n.id, "title": n.title, "project_id": n.project_id}
            for n in nodes
            if n.node_type == NodeType.PROJECT and n.epistemic_status == EpistemicStatus.CONFIRMED
        ][:6]

        suggestions: list[str] = []
        pending_routines = [r for r in enriched_routines if not r["completed_today"]]
        if pending_routines:
            suggestions.append(
                f"Your '{pending_routines[0]['name']}' routine is scheduled today. Want to start?"
            )
        if latest_session and latest_session.open_tasks:
            suggestions.append(
                f"{len(latest_session.open_tasks)} unfinished task(s) from your last session "
                f"({latest_session.open_tasks[0]}). Carry them forward?"
            )

        return {
            "date": today,
            "routines": enriched_routines,
            "reminders": reminders[:10],
            "active_tasks": active_tasks,
            "recent_projects": recent_projects,
            "unfinished_session_tasks": latest_session.open_tasks if latest_session else [],
            "suggestions": suggestions,
        }
