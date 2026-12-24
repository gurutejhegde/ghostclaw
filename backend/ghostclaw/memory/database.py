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

CREATE TABLE IF NOT EXISTS directory_scans (
    id TEXT PRIMARY KEY,
    root_path TEXT NOT NULL,
    project_id TEXT,
    status TEXT NOT NULL DEFAULT 'completed',
    file_count INTEGER NOT NULL DEFAULT 0,
    dir_count INTEGER NOT NULL DEFAULT 0,
    duplicate_groups INTEGER NOT NULL DEFAULT 0,
    relationship_count INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_directory_scans_root ON directory_scans(root_path, created_at DESC);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id TEXT PRIMARY KEY,
    workflow_type TEXT NOT NULL,
    title TEXT NOT NULL,
    project_id TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    owner_agent TEXT NOT NULL DEFAULT 'orchestrator',
    last_completed_step TEXT NOT NULL DEFAULT '',
    completed_steps_json TEXT NOT NULL DEFAULT '[]',
    pending_steps_json TEXT NOT NULL DEFAULT '[]',
    failure_reason TEXT NOT NULL DEFAULT '',
    is_idempotent INTEGER NOT NULL DEFAULT 1,
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    context_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_status ON workflow_runs(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS note_meta (
    filename TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'quick',
    tags_json TEXT NOT NULL DEFAULT '[]',
    project_id TEXT,
    pinned INTEGER NOT NULL DEFAULT 0,
    is_daily INTEGER NOT NULL DEFAULT 0,
    linked_files_json TEXT NOT NULL DEFAULT '[]',
    linked_notes_json TEXT NOT NULL DEFAULT '[]',
    action_items_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_note_meta_proj ON note_meta(project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS routines (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'custom',
    tasks_json TEXT NOT NULL DEFAULT '[]',
    time_preference TEXT NOT NULL DEFAULT '',
    recurrence TEXT NOT NULL DEFAULT 'daily',
    priority TEXT NOT NULL DEFAULT 'medium',
    estimated_minutes INTEGER NOT NULL DEFAULT 30,
    notes TEXT NOT NULL DEFAULT '',
    paused INTEGER NOT NULL DEFAULT 0,
    project_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS routine_completions (
    id TEXT PRIMARY KEY,
    routine_id TEXT NOT NULL,
    completed_date TEXT NOT NULL,
    completed_tasks_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (routine_id) REFERENCES routines(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_routine_comp_date
    ON routine_completions(completed_date DESC, routine_id);

CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    recurrence TEXT NOT NULL DEFAULT 'once',
    linked_routine_id TEXT,
    linked_task TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_fired_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(enabled, due_at ASC);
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
