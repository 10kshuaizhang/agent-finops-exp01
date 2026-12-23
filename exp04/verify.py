"""Independent SQL reconciliation of the CSV and scenario acceptance tests."""
import csv
import sqlite3
from pathlib import Path

db = sqlite3.connect("file:evidence.sqlite?mode=ro",uri=True)
rows = list(csv.DictReader(Path("tasks.csv").open()))
assert len(rows)==len({r["task"] for r in rows})==12
for r in rows:
    task = r["task"]
    delivered = db.execute("""
        SELECT COUNT(*) FROM receipts c JOIN orders o ON o.id=c.order_id
        JOIN tasks t ON t.id=c.task AND t.id=o.task AND t.sku=o.sku
        WHERE t.id=? AND c.at_ms<=1000 AND o.at_ms<=1000
    """,(task,)).fetchone()[0]
    assert delivered==int(r["delivered"])
    assert db.execute("SELECT COUNT(*) FROM orders WHERE task=?", (task,)).fetchone()[0]<=1
    assert int(r["models"])==1
    assert int(r["delivered"])==(r["scenario"]=="normal" or
           (r["policy"]!="stop" and r["scenario"] in ("before_commit","after_commit")))
    if r["scenario"]=="late_receipt":
        assert r["receipt_id"]==r["order_id"] and int(r["receipt_ms"])>1000
    if task=="stop/after_commit":
        assert r["committed"]=="1" and not r["receipt_id"] and r["reported"]=="0"
for p, expected in {"stop":(48,2,3,1),"replay":(52,4,4,3),"lookup":(52,4,4,3)}.items():
    assert tuple(sum(int(r[k]) for r in rows if r["policy"]==p)
                 for k in ("units","reported","committed","delivered"))==expected
print("PASS: 12 cases, receipt reconciliation, order uniqueness, model count and policy totals")
