-- FRIDAY V3 Task Storage Schema
-- SQLite WAL mode with event sourcing and multi-modal evidence tracking

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- Core Tasks
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    goal TEXT NOT NULL,
    acceptance_criteria TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', -- 'pending', 'running', 'paused', 'done', 'failed', 'cancelled'
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    budget_time_sec INTEGER DEFAULT 3600,
    budget_tokens INTEGER DEFAULT 500000,
    active_checkpoint_id TEXT
);

-- Task Nodes (DAG nodes)
CREATE TABLE IF NOT EXISTS task_nodes (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    tool TEXT NOT NULL,
    input_json TEXT NOT NULL DEFAULT '{}',
    dependencies_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending', -- 'pending', 'running', 'done', 'failed', 'skipped'
    output TEXT,
    error TEXT,
    retry_count INTEGER DEFAULT 0,
    created_at REAL NOT NULL,
    completed_at REAL
);

-- Immutable Event Sourcing Journal
CREATE TABLE IF NOT EXISTS task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    node_id TEXT,
    event_type TEXT NOT NULL, -- 'dispatched', 'mcp_message', 'tool_result', 'checkpoint', 'error', 'pause', 'resume'
    payload_json TEXT NOT NULL DEFAULT '{}',
    timestamp REAL NOT NULL
);

-- Checkpoint Snapshots
CREATE TABLE IF NOT EXISTS task_checkpoints (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_index INTEGER NOT NULL DEFAULT 0,
    snapshot_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

-- Multi-Modal Evidence Artifacts
CREATE TABLE IF NOT EXISTS task_evidence (
    id TEXT PRIMARY KEY,
    node_id TEXT NOT NULL REFERENCES task_nodes(id) ON DELETE CASCADE,
    evidence_type TEXT NOT NULL, -- 'git_diff', 'test_log', 'screenshot_png', 'ocr_text'
    artifact_path TEXT NOT NULL,
    verdict TEXT NOT NULL, -- 'VERIFIED', 'NOT_VERIFIED', 'INCONCLUSIVE'
    summary TEXT NOT NULL DEFAULT '',
    timestamp REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_task_nodes_task ON task_nodes(task_id);
CREATE INDEX IF NOT EXISTS idx_task_events_task ON task_events(task_id);
CREATE INDEX IF NOT EXISTS idx_task_evidence_node ON task_evidence(node_id);

