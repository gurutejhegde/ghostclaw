"""Centralized SQLite Intention Graph store with strict epistemic invariants."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import aiosqlite

from ghostclaw.memory.database import init_schema, open_db
from ghostclaw.models.epistemic import (
    ApprovalItem,
    ApprovalStatus,
    EpistemicStatus,
    EpistemicViolationError,
    GraphEdge,
    GraphNode,
    LifecycleState,
    NodeType,
    Provenance,
    WorkSessionCheckpoint,
    new_id,
    utc_now,
)


def _fts_escape(query: str, *, match_any: bool = False) -> str:
    """Turn a free-text query into a safe FTS5 prefix/token expression."""
    tokens = re.findall(r"[A-Za-z0-9_]+", query)
    if not tokens:
        return ""
    sep = " OR " if match_any else " "
    return sep.join(f'"{tok}"*' for tok in tokens)


class IntentionGraphStore:
    """Async SQLite-backed store for the Intention Graph, work sessions, and approvals."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        """Open the database and ensure the schema is initialized."""
        if self._conn is None:
            self._conn = await open_db(self.db_path)
        await init_schema(self._conn)

    async def close(self) -> None:
        """Close the underlying SQLite connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        """Return active connection or raise if uninitialized."""
        if self._conn is None:
            raise RuntimeError("IntentionGraphStore is not initialized. Call initialize() first.")
        return self._conn

    @staticmethod
    def _enforce_epistemic_write(
        target_status: EpistemicStatus,
        *,
        user_confirmed: bool,
        previous_status: EpistemicStatus | None = None,
    ) -> None:
        """Prevent non-confirmed knowledge from being silently marked confirmed."""
        if target_status == EpistemicStatus.CONFIRMED and not user_confirmed:
            if previous_status != EpistemicStatus.CONFIRMED:
                raise EpistemicViolationError(
                    "Cannot mark a node or edge as 'confirmed' without user_confirmed=True."
                )

    @staticmethod
    def _row_to_node(row: aiosqlite.Row) -> GraphNode:
        return GraphNode(
            id=row["id"],
            node_type=NodeType(row["node_type"]),
            title=row["title"],
            content=row["content"],
            project_id=row["project_id"],
            epistemic_status=EpistemicStatus(row["epistemic_status"]),
            lifecycle_state=LifecycleState(row["lifecycle_state"]),
            confidence=row["confidence"],
            metadata=json.loads(row["metadata_json"]),
            provenance=Provenance(
                source_type=row["source_type"],
                source_id=row["source_id"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            ),
        )

    @staticmethod
    def _row_to_edge(row: aiosqlite.Row) -> GraphEdge:
        return GraphEdge(
            id=row["id"],
            source_node_id=row["source_node_id"],
            target_node_id=row["target_node_id"],
            edge_type=row["edge_type"],
            epistemic_status=EpistemicStatus(row["epistemic_status"]),
            confidence=row["confidence"],
            rationale=row["rationale"],
            provenance=Provenance(
                source_type=row["source_type"],
                source_id=row["source_id"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            ),
        )

    async def create_node(self, node: GraphNode, *, user_confirmed: bool = False) -> GraphNode:
        """Persist a new GraphNode after enforcing epistemic rules."""
        self._enforce_epistemic_write(node.epistemic_status, user_confirmed=user_confirmed)
        now = utc_now()
        node.provenance.created_at = now
        node.provenance.updated_at = now

        await self.conn.execute(
            """
            INSERT INTO nodes (
                id, node_type, title, content, project_id,
                epistemic_status, lifecycle_state, confidence, metadata_json,
                source_type, source_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                node.id,
                node.node_type.value,
                node.title,
                node.content,
                node.project_id,
                node.epistemic_status.value,
                node.lifecycle_state.value,
                node.confidence,
                json.dumps(node.metadata),
                node.provenance.source_type,
                node.provenance.source_id,
                node.provenance.created_at.isoformat(),
                node.provenance.updated_at.isoformat(),
            ),
        )
        await self.conn.commit()
        return node

    async def get_node(self, node_id: str) -> GraphNode | None:
        """Fetch a single node by ID."""
        async with self.conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)) as cur:
            row = await cur.fetchone()
        return self._row_to_node(row) if row else None

    async def update_node(
        self,
        node_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        project_id: str | None = None,
        epistemic_status: EpistemicStatus | None = None,
        lifecycle_state: LifecycleState | None = None,
        confidence: float | None = None,
        metadata: dict[str, Any] | None = None,
        user_confirmed: bool = False,
    ) -> GraphNode:
        """Update an existing node while guarding against silent epistemic promotion."""
        existing = await self.get_node(node_id)
        if existing is None:
            raise KeyError(f"Node not found: {node_id}")

        new_status = epistemic_status or existing.epistemic_status
        self._enforce_epistemic_write(
            new_status,
            user_confirmed=user_confirmed,
            previous_status=existing.epistemic_status,
        )

        now = utc_now()
        await self.conn.execute(
            """
            UPDATE nodes
            SET title = ?, content = ?, project_id = ?,
                epistemic_status = ?, lifecycle_state = ?, confidence = ?,
                metadata_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                title if title is not None else existing.title,
                content if content is not None else existing.content,
                project_id if project_id is not None else existing.project_id,
                new_status.value,
                (lifecycle_state or existing.lifecycle_state).value,
                confidence if confidence is not None else existing.confidence,
                json.dumps(metadata if metadata is not None else existing.metadata),
                now.isoformat(),
                node_id,
            ),
        )
        await self.conn.commit()
        updated = await self.get_node(node_id)
        assert updated is not None
        return updated

    async def confirm_node(self, node_id: str, *, confidence: float = 1.0) -> GraphNode:
        """Explicitly confirm a node on behalf of the user."""
        return await self.update_node(
            node_id,
            epistemic_status=EpistemicStatus.CONFIRMED,
            confidence=confidence,
            user_confirmed=True,
        )

    async def list_nodes(
        self,
        *,
        project_id: str | None = None,
        node_type: NodeType | None = None,
        epistemic_status: EpistemicStatus | None = None,
        lifecycle_state: LifecycleState | None = None,
        limit: int = 50,
    ) -> list[GraphNode]:
        """List nodes filtered by optional project, type, epistemic, or lifecycle criteria."""
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if node_type is not None:
            clauses.append("node_type = ?")
            params.append(node_type.value)
        if epistemic_status is not None:
            clauses.append("epistemic_status = ?")
            params.append(epistemic_status.value)
        if lifecycle_state is not None:
            clauses.append("lifecycle_state = ?")
            params.append(lifecycle_state.value)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM nodes {where} ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)

        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [self._row_to_node(r) for r in rows]

    async def list_edges(
        self,
        *,
        project_id: str | None = None,
        limit: int = 200,
    ) -> list[GraphEdge]:
        """List directed edges, optionally scoped to nodes belonging to project_id."""
        if project_id is not None:
            sql = """
                SELECT e.* FROM edges e
                JOIN nodes s ON s.id = e.source_node_id
                JOIN nodes t ON t.id = e.target_node_id
                WHERE s.project_id = ? OR t.project_id = ?
                ORDER BY e.updated_at DESC LIMIT ?
            """
            params: tuple[Any, ...] = (project_id, project_id, limit)
        else:
            sql = "SELECT * FROM edges ORDER BY updated_at DESC LIMIT ?"
            params = (limit,)
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [self._row_to_edge(r) for r in rows]

    async def search(
        self,
        query: str,
        *,
        project_id: str | None = None,
        epistemic_status: EpistemicStatus | None = None,
        limit: int = 20,
        match_any: bool = False,
    ) -> list[GraphNode]:
        """Search nodes using SQLite FTS5, optionally scoped to a project."""
        fts_expr = _fts_escape(query, match_any=match_any)
        if not fts_expr:
            return await self.list_nodes(
                project_id=project_id,
                epistemic_status=epistemic_status,
                limit=limit,
            )

        clauses = ["nodes_fts MATCH ?"]
        params: list[Any] = [fts_expr]
        if project_id is not None:
            clauses.append("n.project_id = ?")
            params.append(project_id)
        if epistemic_status is not None:
            clauses.append("n.epistemic_status = ?")
            params.append(epistemic_status.value)

        sql = f"""
            SELECT n.*
            FROM nodes_fts
            JOIN nodes n ON n.rowid = nodes_fts.rowid
            WHERE {' AND '.join(clauses)}
            ORDER BY bm25(nodes_fts), n.updated_at DESC
            LIMIT ?
        """
        params.append(limit)

        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [self._row_to_node(r) for r in rows]

    async def create_edge(self, edge: GraphEdge, *, user_confirmed: bool = False) -> GraphEdge:
        """Persist a directed typed edge between two existing nodes."""
        self._enforce_epistemic_write(edge.epistemic_status, user_confirmed=user_confirmed)
        now = utc_now()
        edge.provenance.created_at = now
        edge.provenance.updated_at = now

        await self.conn.execute(
            """
            INSERT INTO edges (
                id, source_node_id, target_node_id, edge_type,
                epistemic_status, confidence, rationale,
                source_type, source_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                edge.id,
                edge.source_node_id,
                edge.target_node_id,
                edge.edge_type.value,
                edge.epistemic_status.value,
                edge.confidence,
                edge.rationale,
                edge.provenance.source_type,
                edge.provenance.source_id,
                edge.provenance.created_at.isoformat(),
                edge.provenance.updated_at.isoformat(),
            ),
        )
        await self.conn.commit()
        return edge

    async def get_neighbors(
        self,
        node_id: str,
        *,
        hops: int = 1,
        project_id: str | None = None,
    ) -> tuple[list[GraphNode], list[GraphEdge]]:
        """Traverse 1..3 hops from node_id and return connected nodes and edges."""
        max_hops = max(1, min(hops, 3))
        visited_nodes: set[str] = {node_id}
        frontier: set[str] = {node_id}
        collected_edges: dict[str, GraphEdge] = {}

        for _ in range(max_hops):
            if not frontier:
                break
            placeholders = ",".join("?" for _ in frontier)
            frontier_list = list(frontier)
            sql = (
                f"SELECT * FROM edges WHERE source_node_id IN ({placeholders}) "
                f"OR target_node_id IN ({placeholders})"
            )
            async with self.conn.execute(sql, frontier_list + frontier_list) as cur:
                edge_rows = await cur.fetchall()

            next_frontier: set[str] = set()
            for row in edge_rows:
                edge = self._row_to_edge(row)
                collected_edges[edge.id] = edge
                for neighbor_id in (edge.source_node_id, edge.target_node_id):
                    if neighbor_id not in visited_nodes:
                        visited_nodes.add(neighbor_id)
                        next_frontier.add(neighbor_id)
            frontier = next_frontier

        other_ids = [nid for nid in visited_nodes if nid != node_id]
        if not other_ids:
            return [], list(collected_edges.values())

        placeholders = ",".join("?" for _ in other_ids)
        params: list[Any] = list(other_ids)
        project_filter = ""
        if project_id is not None:
            project_filter = " AND project_id = ?"
            params.append(project_id)

        async with self.conn.execute(
            f"SELECT * FROM nodes WHERE id IN ({placeholders}){project_filter}",
            params,
        ) as cur:
            node_rows = await cur.fetchall()

        nodes = [self._row_to_node(r) for r in node_rows]
        allowed_ids = {n.id for n in nodes} | {node_id}
        edges = [
            e
            for e in collected_edges.values()
            if e.source_node_id in allowed_ids and e.target_node_id in allowed_ids
        ]
        return nodes, edges

    async def save_work_session(self, session: WorkSessionCheckpoint) -> WorkSessionCheckpoint:
        """Persist or update a work-session checkpoint for context recovery."""
        now = utc_now()
        session.updated_at = now
        await self.conn.execute(
            """
            INSERT INTO work_sessions (
                id, project_id, active_intention, open_files_json, open_tasks_json,
                last_decision, next_actions_json, summary, epistemic_status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                project_id = excluded.project_id,
                active_intention = excluded.active_intention,
                open_files_json = excluded.open_files_json,
                open_tasks_json = excluded.open_tasks_json,
                last_decision = excluded.last_decision,
                next_actions_json = excluded.next_actions_json,
                summary = excluded.summary,
                epistemic_status = excluded.epistemic_status,
                updated_at = excluded.updated_at
            """,
            (
                session.id,
                session.project_id,
                session.active_intention,
                json.dumps(session.open_files),
                json.dumps(session.open_tasks),
                session.last_decision,
                json.dumps(session.next_actions),
                session.summary,
                session.epistemic_status.value,
                session.created_at.isoformat(),
                session.updated_at.isoformat(),
            ),
        )
        await self.conn.commit()
        return session

    async def get_latest_work_session(
        self, project_id: str | None = None
    ) -> WorkSessionCheckpoint | None:
        """Retrieve the most recent work-session checkpoint."""
        if project_id is not None:
            sql = (
                "SELECT * FROM work_sessions WHERE project_id = ? "
                "ORDER BY updated_at DESC LIMIT 1"
            )
            params: tuple[Any, ...] = (project_id,)
        else:
            sql = "SELECT * FROM work_sessions ORDER BY updated_at DESC LIMIT 1"
            params = ()

        async with self.conn.execute(sql, params) as cur:
            row = await cur.fetchone()
        if not row:
            return None

        return WorkSessionCheckpoint(
            id=row["id"],
            project_id=row["project_id"],
            active_intention=row["active_intention"],
            open_files=json.loads(row["open_files_json"]),
            open_tasks=json.loads(row["open_tasks_json"]),
            last_decision=row["last_decision"],
            next_actions=json.loads(row["next_actions_json"]),
            summary=row["summary"],
            epistemic_status=EpistemicStatus(row["epistemic_status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    async def create_approval(self, item: ApprovalItem) -> ApprovalItem:
        """Queue a proposed memory change or external action for user approval."""
        await self.conn.execute(
            """
            INSERT INTO approvals (
                id, action_tier, target_type, target_id, proposed_by,
                summary, payload_json, status, created_at, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.id,
                item.action_tier.value,
                item.target_type,
                item.target_id,
                item.proposed_by,
                item.summary,
                json.dumps(item.payload),
                item.status.value,
                item.created_at.isoformat(),
                item.resolved_at.isoformat() if item.resolved_at else None,
            ),
        )
        await self.conn.commit()
        return item

    async def list_approvals(self, status: ApprovalStatus | None = None) -> list[ApprovalItem]:
        """List approval items, optionally filtered by status."""
        if status is not None:
            sql = "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC"
            params: tuple[Any, ...] = (status.value,)
        else:
            sql = "SELECT * FROM approvals ORDER BY created_at DESC"
            params = ()

        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()

        return [
            ApprovalItem(
                id=r["id"],
                action_tier=r["action_tier"],
                target_type=r["target_type"],
                target_id=r["target_id"],
                proposed_by=r["proposed_by"],
                summary=r["summary"],
                payload=json.loads(r["payload_json"]),
                status=ApprovalStatus(r["status"]),
                created_at=datetime.fromisoformat(r["created_at"]),
                resolved_at=(
                    datetime.fromisoformat(r["resolved_at"]) if r["resolved_at"] else None
                ),
            )
            for r in rows
        ]

    async def record_ppi_activity(
        self,
        *,
        project_id: str | None,
        category: str,
        duration_minutes: int,
        source: str = "manual",
        summary: str = "",
        epistemic_status: EpistemicStatus = EpistemicStatus.OBSERVED,
        occurred_at: datetime | None = None,
    ) -> str:
        """Persist a work-focused activity/time span for PPI analysis."""
        act_id = new_id("act")
        ts = (occurred_at or utc_now()).isoformat()
        await self.conn.execute(
            """
            INSERT INTO ppi_activity_logs (
                id, project_id, category, duration_minutes, source,
                summary, epistemic_status, occurred_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                act_id,
                project_id,
                category,
                max(1, duration_minutes),
                source,
                summary,
                epistemic_status.value,
                ts,
            ),
        )
        await self.conn.commit()
        return act_id

    async def list_ppi_activities(
        self,
        *,
        since: datetime | None = None,
        project_id: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Retrieve PPI activity spans filtered by optional time window and project."""
        clauses: list[str] = []
        params: list[Any] = []
        if since is not None:
            clauses.append("occurred_at >= ?")
            params.append(since.isoformat())
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM ppi_activity_logs {where} ORDER BY occurred_at DESC LIMIT ?"
        params.append(limit)
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def record_ppi_feedback(
        self,
        *,
        recommendation_key: str,
        outcome: str,
        user_note: str = "",
    ) -> str:
        """Persist user feedback on a PPI recommendation so the system learns."""
        fb_id = new_id("fb")
        await self.conn.execute(
            """
            INSERT INTO ppi_feedback (id, recommendation_key, outcome, user_note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (fb_id, recommendation_key, outcome, user_note, utc_now().isoformat()),
        )
        await self.conn.commit()
        return fb_id

    async def list_ppi_feedback(self, *, limit: int = 200) -> list[dict[str, Any]]:
        """List historical PPI recommendation feedback."""
        async with self.conn.execute(
            "SELECT * FROM ppi_feedback ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def create_conversation(
        self,
        *,
        project_id: str | None = None,
        title: str = "New conversation",
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Create a persistent conversation thread."""
        conv_id = new_id("conv")
        now = utc_now().isoformat()
        clean_title = title.strip()[:80] or "New conversation"
        await self.conn.execute(
            """
            INSERT INTO conversations (
                id, project_id, title, provider, model, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (conv_id, project_id, clean_title, provider, model, now, now),
        )
        await self.conn.commit()
        return {
            "id": conv_id,
            "project_id": project_id,
            "title": clean_title,
            "provider": provider,
            "model": model,
            "created_at": now,
            "updated_at": now,
        }

    async def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        """Fetch a single conversation record including its selected provider/model."""
        async with self.conn.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def set_conversation_model(
        self, conversation_id: str, *, provider: str | None, model: str | None
    ) -> bool:
        """Persist the user-selected provider and model for a conversation scope."""
        cur = await self.conn.execute(
            "UPDATE conversations SET provider = ?, model = ?, updated_at = ? WHERE id = ?",
            (provider, model, utc_now().isoformat(), conversation_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def list_conversations(
        self, *, project_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List saved conversation threads, most recent first."""
        if project_id is not None:
            sql = (
                "SELECT * FROM conversations WHERE project_id = ? "
                "ORDER BY updated_at DESC LIMIT ?"
            )
            params: tuple[Any, ...] = (project_id, limit)
        else:
            sql = "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT ?"
            params = (limit,)
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def append_message(
        self,
        *,
        conversation_id: str,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append a message to a persistent conversation thread."""
        msg_id = new_id("msg")
        now = utc_now().isoformat()
        await self.conn.execute(
            """
            INSERT INTO conversation_messages (
                id, conversation_id, role, content, meta_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (msg_id, conversation_id, role, content, json.dumps(meta or {}), now),
        )
        await self.conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        await self.conn.commit()
        return {
            "id": msg_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "meta": meta or {},
            "created_at": now,
        }

    async def get_conversation_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        """Return ordered messages for a conversation thread."""
        async with self.conn.execute(
            "SELECT * FROM conversation_messages WHERE conversation_id = ? "
            "ORDER BY created_at ASC",
            (conversation_id,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            {
                "id": r["id"],
                "conversation_id": r["conversation_id"],
                "role": r["role"],
                "content": r["content"],
                "meta": json.loads(r["meta_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    async def rename_conversation(self, conversation_id: str, title: str) -> bool:
        """Update a conversation thread title."""
        clean = title.strip()[:120]
        if not clean:
            return False
        cur = await self.conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (clean, utc_now().isoformat(), conversation_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_conversation(self, conversation_id: str) -> bool:
        """Delete a conversation thread and its messages."""
        cur = await self.conn.execute(
            "DELETE FROM conversations WHERE id = ?",
            (conversation_id,),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def resolve_approval(self, approval_id: str, status: ApprovalStatus) -> ApprovalItem:
        """Approve or reject a queued item."""
        if status == ApprovalStatus.PENDING:
            raise ValueError("Cannot resolve an approval back to pending.")
        resolved_at = utc_now()
        cur = await self.conn.execute(
            "UPDATE approvals SET status = ?, resolved_at = ? WHERE id = ?",
            (status.value, resolved_at.isoformat(), approval_id),
        )
        if cur.rowcount == 0:
            raise KeyError(f"Approval not found: {approval_id}")
        await self.conn.commit()

        items = await self.list_approvals()
        for item in items:
            if item.id == approval_id:
                return item
        raise KeyError(f"Approval not found after update: {approval_id}")

    async def record_audit_log(
        self,
        *,
        action_type: str,
        target: str = "",
        command: list[str] | None = None,
        ok: bool = True,
        detail: str = "",
        approval_id: str | None = None,
    ) -> str:
        """Record an executed action or command in the local SQLite audit log."""
        audit_id = new_id("audit")
        await self.conn.execute(
            """
            INSERT INTO audit_log (
                id, action_type, target, command_json, ok, detail, approval_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_id,
                action_type,
                target,
                json.dumps(command or []),
                1 if ok else 0,
                detail,
                approval_id,
                utc_now().isoformat(),
            ),
        )
        await self.conn.commit()
        return audit_id

    async def list_audit_logs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent audit log entries."""
        async with self.conn.execute(
            "SELECT * FROM audit_log ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            {
                "id": r["id"],
                "action_type": r["action_type"],
                "target": r["target"],
                "command": json.loads(r["command_json"]),
                "ok": bool(r["ok"]),
                "detail": r["detail"],
                "approval_id": r["approval_id"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
