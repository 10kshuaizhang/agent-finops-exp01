"""SQLite persistence.

Two files per variant state dir (HANDOFF §8):
  workflow.sqlite - local task checkpoint + workflow events (the agent's own memory)
  service.sqlite  - simulated order service + simulated model-call ledger + tool-call ledger
                    (the "outside world"; written independently of the workflow checkpoint)
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

WORKFLOW_DB = "workflow.sqlite"
SERVICE_DB = "service.sqlite"

WORKFLOW_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id                   TEXT PRIMARY KEY,
    case_id                   TEXT NOT NULL,
    variant                   TEXT NOT NULL,
    operation_key             TEXT NOT NULL UNIQUE,
    input_json                TEXT NOT NULL,
    workflow_status           TEXT NOT NULL,
    last_observed_tool_status TEXT,
    created_at                INTEGER NOT NULL,
    updated_at                INTEGER NOT NULL,
    task_confirmed_at         INTEGER,
    failure_reason            TEXT,
    order_id                  TEXT,
    confirmation_json         TEXT
);
CREATE TABLE IF NOT EXISTS events (
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id       TEXT NOT NULL UNIQUE,
    experiment_id  TEXT NOT NULL,
    variant        TEXT NOT NULL,
    task_id        TEXT,
    run_id         TEXT NOT NULL,
    virtual_time   INTEGER NOT NULL,
    event_type     TEXT NOT NULL,
    model_call_id  TEXT,
    operation_key  TEXT,
    status         TEXT,
    details_json   TEXT NOT NULL,
    wall_time_utc  TEXT NOT NULL
);
"""

SERVICE_SCHEMA = """
CREATE TABLE IF NOT EXISTS service_requests (
    operation_key           TEXT PRIMARY KEY,
    request_parameters      TEXT NOT NULL,
    accepted_at             INTEGER NOT NULL,
    scheduled_completion_at INTEGER NOT NULL,
    final_outcome           TEXT NOT NULL,
    service_status          TEXT NOT NULL,
    order_id                TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS model_call_ledger (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,
    model_call_id   TEXT NOT NULL UNIQUE,
    experiment_id   TEXT NOT NULL,
    variant         TEXT NOT NULL,
    task_id         TEXT NOT NULL,
    run_id          TEXT NOT NULL,
    virtual_time    INTEGER NOT NULL,
    model           TEXT NOT NULL,
    prompt_sha256   TEXT NOT NULL,
    output_json     TEXT NOT NULL,
    execution_mode  TEXT NOT NULL,
    cost_basis      TEXT NOT NULL,
    actual_cost     REAL,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    wall_time_utc   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_call_ledger (
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    tool_call_id   TEXT NOT NULL UNIQUE,
    experiment_id  TEXT NOT NULL,
    variant        TEXT NOT NULL,
    task_id        TEXT NOT NULL,
    run_id         TEXT NOT NULL,
    virtual_time   INTEGER NOT NULL,
    tool_name      TEXT NOT NULL,
    operation_key  TEXT NOT NULL,
    outcome        TEXT NOT NULL,
    details_json   TEXT NOT NULL,
    wall_time_utc  TEXT NOT NULL
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def connect_rw(path: Path, schema: str) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=FULL")
    conn.executescript(schema)
    conn.commit()
    return conn


def connect_ro(path: Path) -> sqlite3.Connection:
    """Read-only connection: analysis must never be able to add calls (HANDOFF §8)."""
    if not path.exists():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


class WorkflowStore:
    """Local checkpoint. Every write commits immediately so a crash loses at most the in-flight step."""

    def __init__(self, state_dir: Path):
        self.conn = connect_rw(Path(state_dir) / WORKFLOW_DB, WORKFLOW_SCHEMA)

    # --- meta -----------------------------------------------------------
    def get_meta(self, key: str):
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return None if row is None else row["value"]

    def set_meta(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    # --- tasks ----------------------------------------------------------
    def get_task(self, task_id: str):
        return self.conn.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()

    def create_task(self, *, task_id, case_id, variant, operation_key, task_input, at) -> sqlite3.Row:
        with self.conn:
            self.conn.execute(
                """INSERT INTO tasks(task_id, case_id, variant, operation_key, input_json, workflow_status,
                                     last_observed_tool_status, created_at, updated_at)
                   VALUES(?,?,?,?,?,'NEW',NULL,?,?)""",
                (task_id, case_id, variant, operation_key, canonical_json(task_input), at, at),
            )
        return self.get_task(task_id)

    def update_task(self, task_id: str, at: int, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.conn:
            self.conn.execute(
                f"UPDATE tasks SET {cols}, updated_at=? WHERE task_id=?",
                (*fields.values(), at, task_id),
            )

    # --- events ---------------------------------------------------------
    def append_event(self, *, experiment_id, variant, task_id, run_id, virtual_time, event_type,
                     model_call_id=None, operation_key=None, status=None, details=None) -> str:
        event_id = new_id("evt")
        with self.conn:
            self.conn.execute(
                """INSERT INTO events(event_id, experiment_id, variant, task_id, run_id, virtual_time,
                                      event_type, model_call_id, operation_key, status, details_json, wall_time_utc)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (event_id, experiment_id, variant, task_id, run_id, virtual_time, event_type,
                 model_call_id, operation_key, status, canonical_json(details or {}), utc_now()),
            )
        return event_id


class ServiceStore:
    """The simulated external world: order service rows + model-call and tool-call ledgers."""

    def __init__(self, state_dir: Path):
        self.conn = connect_rw(Path(state_dir) / SERVICE_DB, SERVICE_SCHEMA)
