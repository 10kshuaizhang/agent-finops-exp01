"""Deterministic fault injection. Run in an empty directory with Python 3."""
import csv
import json
import sqlite3
from pathlib import Path

DB = Path("evidence.sqlite")
if DB.exists():
    raise SystemExit("Use an empty output directory.")
db = sqlite3.connect(DB)
db.executescript("""
CREATE TABLE tasks (id TEXT PRIMARY KEY, policy TEXT, scenario TEXT, sku TEXT);
CREATE TABLE orders (id INTEGER PRIMARY KEY, task TEXT UNIQUE, sku TEXT, at_ms INT);
CREATE TABLE receipts (task TEXT, order_id INT, at_ms INT);
CREATE TABLE events (task TEXT, at_ms INT, kind TEXT);
""")
DEADLINE = 1000
SCENARIOS = ("normal", "before_commit", "after_commit", "late_receipt")
POLICIES = ("stop", "replay", "lookup")
for policy in POLICIES:
    for scenario in SCENARIOS:
        task = policy + "/" + scenario
        sku = "book-1"
        db.execute("INSERT INTO tasks VALUES (?,?,?,?)", (task, policy, scenario, sku))
        now = 0

        def event(kind, duration=0):
            global now
            now += duration
            db.execute("INSERT INTO events VALUES (?,?,?)", (task, now, kind))

        def submit(fault=None):
            event("submit", 40)
            if fault == "before_commit":
                event("timeout", 200)
                raise TimeoutError
            db.execute("INSERT OR IGNORE INTO orders(task,sku,at_ms) VALUES (?,?,?)",
                       (task, sku, now))
            db.commit()
            if fault == "after_commit":
                event("timeout", 200)
                raise TimeoutError
            return db.execute("SELECT id FROM orders WHERE task=?", (task,)).fetchone()[0]

        event("model", 100)
        try:
            order_id = submit(scenario)
        except TimeoutError:
            if policy == "stop":
                continue
            order_id = None
            if policy == "lookup":
                event("lookup", 20)
                row = db.execute("SELECT id FROM orders WHERE task=?", (task,)).fetchone()
                if row:
                    order_id = row[0]
            if order_id is None:
                order_id = submit()
        event("agent_done")
        now += 1000 if scenario == "late_receipt" else 10
        db.execute("INSERT INTO receipts VALUES (?,?,?)", (task, order_id, now))
db.commit()

# Evaluator consumes ledgers and the client receipt independently of policy logic.
rows = []
for task, policy, scenario, sku in db.execute("SELECT * FROM tasks ORDER BY rowid"):
    events = list(db.execute("SELECT kind,at_ms FROM events WHERE task=?", (task,)))
    orders = list(db.execute("SELECT id,sku,at_ms FROM orders WHERE task=?", (task,)))
    receipts = list(db.execute("SELECT order_id,at_ms FROM receipts WHERE task=?", (task,)))
    committed = len(orders) == 1 and orders[0][1] == sku and orders[0][2] <= DEADLINE
    delivered = committed and any(i == orders[0][0] and t <= DEADLINE for i,t in receipts)
    kinds = [k for k,t in events]
    model, submit_count, lookup = (kinds.count(k) for k in ("model","submit","lookup"))
    rows.append(dict(task=task,policy=policy,scenario=scenario,models=model,submits=submit_count,
                     lookups=lookup,units=10*model+2*submit_count+lookup,orders=len(orders),
                     order_id=orders[0][0] if orders else None,receipt_id=receipts[0][0] if receipts else None,
                     receipt_ms=receipts[0][1] if receipts else None,
                     reported=int(any(k=="agent_done" and t<=DEADLINE for k,t in events)),
                     committed=int(committed),delivered=int(delivered)))
with open("tasks.csv","w",newline="") as f:
    w = csv.DictWriter(f,fieldnames=rows[0])
    w.writeheader()
    w.writerows(rows)
summary = {}
for p in POLICIES:
    group = [r for r in rows if r["policy"]==p]
    summary[p] = {k:sum(r[k] for r in group) for k in
                  ("models","submits","lookups","units","reported","committed","delivered")}
Path("summary.json").write_text(json.dumps(summary,indent=2)+"\n")
print(json.dumps(summary,indent=2))
