"""SQLite connection management and idempotent schema migrations for GhostClaw."""

from pathlib import Path

import aiosqlite

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    node_type TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    project_id TEXT,
    epistemic_status TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.5,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_nodes_project_id ON nodes(project_id);
CREATE INDEX IF NOT EXISTS idx_nodes_epistemic ON nodes(epistemic_status);
CREATE INDEX IF NOT EXISTS idx_nodes_lifecycle ON nodes(lifecycle_state);
CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(node_type);

CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
    title,
    content,
    project_id,
    content='nodes',
    content_rowid='rowid'
);

CREATE TRIGGER IF NOT EXISTS nodes_ai AFTER INSERT ON nodes BEGIN
    INSERT INTO nodes_fts(rowid, title, content, project_id)
    VALUES (new.rowid, new.title, new.content, COALESCE(new.project_id, ''));
END;

CREATE TRIGGER IF NOT EXISTS nodes_ad AFTER DELETE ON nodes BEGIN
    INSERT INTO nodes_fts(nodes_fts, rowid, title, content, project_id)
    VALUES ('delete', old.rowid, old.title, old.content, COALESCE(old.project_id, ''));
END;

CREATE TRIGGER IF NOT EXISTS nodes_au AFTER UPDATE ON nodes BEGIN
    INSERT INTO nodes_fts(nodes_fts, rowid, title, content, project_id)
    VALUES ('delete', old.rowid, old.title, old.content, COALESCE(old.project_id, ''));
    INSERT INTO nodes_fts(rowid, title, content, project_id)
    VALUES (new.rowid, new.title, new.content, COALESCE(new.project_id, ''));
END;

CREATE TABLE IF NOT EXISTS edges (
    id TEXT PRIMARY KEY,
    source_node_id TEXT NOT NULL,
    target_node_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    epistemic_status TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.5,
    rationale TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (source_node_id) REFERENCES nodes(id) ON DELETE CASCADE,
    FOREIGN KEY (target_node_id) REFERENCES nodes(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_node_id);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_node_id);

CREATE TABLE IF NOT EXISTS work_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    active_intention TEXT NOT NULL DEFAULT '',
    open_files_json TEXT NOT NULL DEFAULT '[]',
    open_tasks_json TEXT NOT NULL DEFAULT '[]',
    last_decision TEXT NOT NULL DEFAULT '',
    next_actions_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    epistemic_status TEXT NOT NULL DEFAULT 'observed',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_work_sessions_project ON work_sessions(project_id, updated_at);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    action_tier TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    proposed_by TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);

CREATE TABLE IF NOT EXISTS permissions (
    id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL,
    scope_value TEXT NOT NULL,
    granted INTEGER NOT NULL DEFAULT 0,
    granted_at TEXT,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    action_type TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    command_json TEXT NOT NULL DEFAULT '[]',
    ok INTEGER NOT NULL DEFAULT 1,
    detail TEXT NOT NULL DEFAULT '',
    approval_id TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_log_created ON audit_log(created_at DESC);

CREATE TABLE IF NOT EXISTS ppi_activity_logs (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    category TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    summary TEXT NOT NULL DEFAULT '',
    epistemic_status TEXT NOT NULL DEFAULT 'observed',
    occurred_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ppi_activity_time ON ppi_activity_logs(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_ppi_activity_proj ON ppi_activity_logs(project_id);

CREATE TABLE IF NOT EXISTS ppi_feedback (
    id TEXT PRIMARY KEY,
    recommendation_key TEXT NOT NULL,
    outcome TEXT NOT NULL,
    user_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ppi_feedback_key ON ppi_feedback(recommendation_key);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    title TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_conversations_proj ON conversations(project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_conv_messages_conv
    ON conversation_messages(conversation_id, created_at ASC);
"""


async def open_db(db_path: Path) -> aiosqlite.Connection:
    """Open an async SQLite connection configured with WAL, FKs, and busy timeout."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(db_path)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA foreign_keys=ON;")
    await conn.execute("PRAGMA busy_timeout=5000;")
    return conn


async def init_schema(conn: aiosqlite.Connection) -> None:
    """Apply idempotent schema initialization and record schema version."""
    await conn.executescript(SCHEMA_SQL)
    # Idempotent migrations for existing databases
    async with conn.execute("PRAGMA table_info(conversations)") as cur:
        cols = {row[1] for row in await cur.fetchall()}
    if "provider" not in cols:
        await conn.execute("ALTER TABLE conversations ADD COLUMN provider TEXT")
    if "model" not in cols:
        await conn.execute("ALTER TABLE conversations ADD COLUMN model TEXT")
    await conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations (version, applied_at)
        VALUES (?, datetime('now'))
        """,
        (SCHEMA_VERSION,),
    )
    await conn.commit()
