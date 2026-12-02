"""Per-strategy SQLite stores and JSONL export of the four raw evidence types.

Analysis opens these files read-only and must not add billable events.
No wall-clock fields are stored, so a second run with the same code is byte-identical.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import STRATEGIES

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    case_id         TEXT NOT NULL,
    task_id         TEXT NOT NULL,
    strategy        TEXT NOT NULL,
    operation_key   TEXT NOT NULL,
    expected_sku    TEXT NOT NULL,
    expected_qty    INTEGER NOT NULL,
    response_lost   INTEGER NOT NULL,
    PRIMARY KEY (task_id)
);
CREATE TABLE IF NOT EXISTS service_requests (
    operation_key   TEXT PRIMARY KEY,
    order_id        TEXT NOT NULL UNIQUE,
    task_id         TEXT NOT NULL,
    case_id         TEXT NOT NULL,
    sku             TEXT NOT NULL,
    quantity        INTEGER NOT NULL,
    accepted_at     INTEGER NOT NULL,
    completed_at    INTEGER,
    service_status  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS service_events (
    event_id        TEXT PRIMARY KEY,
    case_id         TEXT,
    task_id         TEXT,
    operation_key   TEXT,
    order_id        TEXT,
    virtual_time    INTEGER NOT NULL,
    seq             INTEGER NOT NULL,
    event_type      TEXT NOT NULL,
    result          TEXT,
    details_json    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_events (
    event_id        TEXT PRIMARY KEY,
    case_id         TEXT,
    task_id         TEXT,
    operation_key   TEXT,
    order_id        TEXT,
    virtual_time    INTEGER NOT NULL,
    seq             INTEGER NOT NULL,
    event_type      TEXT NOT NULL,
    result          TEXT,
    details_json    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inbox_messages (
    message_id      TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL,
    task_id         TEXT NOT NULL,
    operation_key   TEXT NOT NULL,
    order_id        TEXT NOT NULL,
    sku             TEXT NOT NULL,
    quantity        INTEGER NOT NULL,
    virtual_time    INTEGER NOT NULL,
    seq             INTEGER NOT NULL,
    message_type    TEXT NOT NULL,
    body_json       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_records (
    charge_event_id TEXT PRIMARY KEY,
    source_event_id TEXT NOT NULL,
    case_id         TEXT,
    task_id         TEXT,
    charge_type     TEXT NOT NULL,
    quantity        TEXT NOT NULL,
    virtual_time    INTEGER NOT NULL,
    seq             INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS svc_evt_time_seq ON service_events(virtual_time, seq);
CREATE UNIQUE INDEX IF NOT EXISTS wf_evt_time_seq ON workflow_events(virtual_time, seq);
CREATE UNIQUE INDEX IF NOT EXISTS inbox_time_seq ON inbox_messages(virtual_time, seq);
CREATE UNIQUE INDEX IF NOT EXISTS usage_time_seq ON usage_records(virtual_time, seq);
"""

# Combined JSONL tables (plus service_requests, which is service ground truth).
RAW_TABLES = (
    "tasks",
    "service_requests",
    "service_events",
    "workflow_events",
    "inbox_messages",
    "usage_records",
)

# Row order that must be stable for byte-identical exports.
TABLE_ORDER = {
    "tasks": "case_id, task_id",
    "service_requests": "case_id, operation_key",
    "service_events": "virtual_time, seq, event_id",
    "workflow_events": "virtual_time, seq, event_id",
    "inbox_messages": "virtual_time, seq, message_id",
    "usage_records": "virtual_time, seq, charge_event_id",
}


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def connect_rw(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=FULL")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def connect_ro(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


class StrategyStore:
    """Isolated state for one strategy (stop or recover)."""

    def __init__(self, path: Path, strategy: str):
        if strategy not in STRATEGIES:
            raise ValueError(f"unknown strategy {strategy!r}")
        self.path = Path(path)
        self.strategy = strategy
        self.conn = connect_rw(self.path)
        self._seq = 0
        self._time = 0

    def set_meta(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def set_time(self, virtual_time: int) -> None:
        self._time = virtual_time
        self._seq = 0

    @property
    def time(self) -> int:
        return self._time

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def insert_task(self, case: dict) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO tasks(case_id, task_id, strategy, operation_key,
                                     expected_sku, expected_qty, response_lost)
                   VALUES(?,?,?,?,?,?,?)""",
                (case["case_id"], case["task_id"], self.strategy, case["operation_key"],
                 case["expected_sku"], case["expected_qty"], int(case["response_lost"])),
            )

    def add_service_event(self, *, event_type, result=None, case_id=None, task_id=None,
                          operation_key=None, order_id=None, details=None) -> tuple[str, int]:
        seq = self.next_seq()
        event_id = f"svc-{self.strategy}-t{self._time}-s{seq:03d}-{event_type}-{case_id or 'na'}"
        with self.conn:
            self.conn.execute(
                """INSERT INTO service_events(event_id, case_id, task_id, operation_key, order_id,
                                              virtual_time, seq, event_type, result, details_json)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (event_id, case_id, task_id, operation_key, order_id, self._time, seq,
                 event_type, result, canonical_json(details or {})),
            )
        return event_id, seq

    def add_workflow_event(self, *, event_type, result=None, case_id=None, task_id=None,
                           operation_key=None, order_id=None, details=None) -> tuple[str, int]:
        seq = self.next_seq()
        event_id = f"wf-{self.strategy}-t{self._time}-s{seq:03d}-{event_type}-{case_id or 'na'}"
        with self.conn:
            self.conn.execute(
                """INSERT INTO workflow_events(event_id, case_id, task_id, operation_key, order_id,
                                               virtual_time, seq, event_type, result, details_json)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (event_id, case_id, task_id, operation_key, order_id, self._time, seq,
                 event_type, result, canonical_json(details or {})),
            )
        return event_id, seq

    def add_inbox_message(self, *, case_id, task_id, operation_key, order_id, sku, quantity,
                          message_type, body=None) -> tuple[str, int]:
        seq = self.next_seq()
        message_id = f"inbox-{self.strategy}-t{self._time}-s{seq:03d}-{case_id}"
        body = dict(body or {})
        body.update({
            "message_type": message_type,
            "case_id": case_id,
            "task_id": task_id,
            "operation_key": operation_key,
            "order_id": order_id,
            "sku": sku,
            "quantity": quantity,
            "virtual_time": self._time,
        })
        with self.conn:
            self.conn.execute(
                """INSERT INTO inbox_messages(message_id, case_id, task_id, operation_key, order_id,
                                              sku, quantity, virtual_time, seq, message_type, body_json)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (message_id, case_id, task_id, operation_key, order_id, sku, quantity,
                 self._time, seq, message_type, canonical_json(body)),
            )
        return message_id, seq

    def add_usage(self, *, charge_type, source_event_id, case_id, task_id, quantity="1") -> tuple[str, int]:
        seq = self.next_seq()
        charge_event_id = f"chg-{self.strategy}-t{self._time}-s{seq:03d}-{charge_type}-{case_id}"
        with self.conn:
            self.conn.execute(
                """INSERT INTO usage_records(charge_event_id, source_event_id, case_id, task_id,
                                             charge_type, quantity, virtual_time, seq)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (charge_event_id, source_event_id, case_id, task_id, charge_type, str(quantity),
                 self._time, seq),
            )
        return charge_event_id, seq

    def close(self) -> None:
        self.conn.close()


def rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    order = TABLE_ORDER[table]
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()]


def export_jsonl(path: Path, records: list[dict]) -> None:
    text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in records)
    path.write_text(text, encoding="utf-8")


def combine_exports(output_dir: Path, strategy_paths: dict[str, Path]) -> dict[str, Path]:
    """Write combined JSONL files (strategy column added) plus copy nothing from the DBs."""
    output_dir = Path(output_dir)
    written = {}
    for table in RAW_TABLES:
        combined = []
        for strategy in STRATEGIES:
            conn = connect_ro(strategy_paths[strategy])
            try:
                for r in rows(conn, table):
                    rec = dict(r)
                    rec["strategy"] = strategy
                    combined.append(rec)
            finally:
                conn.close()
        dest = output_dir / f"{table}.jsonl"
        export_jsonl(dest, combined)
        written[table] = dest
    return written
