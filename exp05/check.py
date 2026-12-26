from pathlib import Path
import json
import statistics
from run import catalog, payload, score

tools = catalog()
for n in (3, 10, 30, 60):
    body = (Path(__file__).parent / "offline" / f"request-{n}.json").read_bytes()
    assert body == payload("offline", tools[:n])
    assert json.loads(body)["tools"] == tools[:n]


def choice(name, args):
    return {"tool_calls": [{"function": {"name": name, "arguments": args}}]}


valid = '{"product":"blue mug","quantity":2}'
assert score(choice("create_order", valid))
assert not score(choice("cancel_order", valid))
assert not score(choice("create_order", valid.replace("2","1")))
assert not score(choice("create_order", "invalid"))
assert not score({})
base = len(payload("offline", tools[:3]))
deltas = [len(payload("offline", tools[:3]+[extra])) - base for extra in tools[3:]]
assert sum(deltas) == len(payload("offline", tools)) - base
print("Extra bytes per added tool (min, median, max):",
      min(deltas), statistics.median(deltas), max(deltas))
