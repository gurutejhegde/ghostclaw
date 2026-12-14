---
name: memory-engineering
description: >-
  Guidelines for GhostClaw's Hybrid Memory and SQLite Intention Graph (WAL mode,
  FTS5 search, typed edges, lifecycle states, provenance, and context recovery).
  Use when designing schemas, queries, migrations, or memory retrieval logic.
---

# Memory Engineering

Governs GhostClaw's centralized SQLite Intention Graph and ephemeral agent working memory.

## When to Use

- Designing or migrating SQLite tables, `FTS5` indexes, or `aiosqlite` queries.
- Implementing Intention Graph node/edge CRUD, lifecycle transitions, or work-session context recovery.
- Optimizing memory retrieval for LLM context windows.

## Engineering Guidelines

1. **SQLite Configuration:** Always open `ghostclaw.db` with `PRAGMA journal_mode=WAL;`, `PRAGMA foreign_keys=ON;`, and `PRAGMA busy_timeout=5000;`.
2. **Intention Graph Model:** Model explicit typed nodes (intention, project, decision, resource, task, observation) and typed edges with:
   - `epistemic_status` (`confirmed`, `observed`, `agent_reported`, `hypothesis`, `unknown`)
   - `lifecycle_state` (`active`, `paused`, `completed`, `abandoned`, `postponed`, `uncertain`)
   - `provenance` (`source_type`, `source_id`, `created_at`, `updated_at`)
3. **Hybrid Retrieval:** Use SQLite `FTS5` for lexical search combined with graph neighborhood traversal (1–2 hops) and recency/lifecycle weighting. Do not add a paid or external vector database in V1.
4. **Idempotent Migrations:** Keep schema initialization and migrations deterministic and versioned so existing user databases upgrade safely.
5. **Context Recovery:** Persist work-session checkpoints (active intention, open files/tasks, last decision, next actions) so interrupted sessions resume cleanly.

## Example: Safe SQLite Connection Setup

```python
async def open_db(db_path: Path) -> aiosqlite.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(db_path)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA foreign_keys=ON;")
    await conn.execute("PRAGMA busy_timeout=5000;")
    return conn
```

## Verification Criteria

- Unit tests use temporary/in-memory SQLite databases and verify WAL, foreign keys, `FTS5` search, and lifecycle transitions.
- Epistemic invariants are enforced at the store layer (e.g., rejecting silent promotion from `hypothesis` to `confirmed` without user/approval flag).
- Concurrent async reads/writes in tests complete without `database is locked` errors.
