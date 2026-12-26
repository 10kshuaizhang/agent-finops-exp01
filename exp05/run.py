"""Python 3.10+. Offline by default. No business tools are executed."""
import argparse
import json
import os
import random
import time
import urllib.request
from pathlib import Path


def function(name, description, **fields):
    properties = {key: {"type": kind} for key, kind in fields.items()}
    return {"type": "function", "function": {
        "name": name, "description": description, "strict": True,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(fields), "additionalProperties": False}}}


def catalog():
    tools = [
        function("create_order", "Place a new order using the product name and quantity.",
                 product="string", quantity="integer"),
        function("get_order", "Look up an existing order.", order_id="string"),
        function("cancel_order", "Cancel an existing order.", order_id="string")]
    resources = ("invoice refund shipment subscription payment address customer coupon "
                 "credit_note return warranty discount gift_card warehouse tax_rate "
                 "receipt contract quote reservation").split()
    for resource in resources:
        for verb in ("get", "archive", "restore"):
            tools.append(function(f"{verb}_{resource}",
                                  f"{verb.capitalize()} a {resource.replace('_', ' ')} by ID.",
                                  **{resource+"_id": "string"}))
    return tools


def payload(model, tools):
    return json.dumps({
        "model": model, "messages": [
            {"role": "system", "content": "Select the appropriate tool. Use the singular product name in lowercase."},
            {"role": "user", "content": "Please order two blue mugs."}],
        "tools": tools, "tool_choice": "auto", "parallel_tool_calls": False,
        "max_completion_tokens": 256, "store": False}, separators=(",", ":")).encode()


def score(message):
    calls = message.get("tool_calls") or []
    if len(calls) != 1:
        return False
    fn = calls[0]["function"]
    try:
        args = json.loads(fn["arguments"])
    except (ValueError, TypeError):
        return False
    return (fn["name"] == "create_order" and
            args == {"product": "blue mug", "quantity": 2} and
            type(args["quantity"]) is int)


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-model", help="Opt in to 12 paid Chat Completions requests")
    parser.add_argument("--out", required=True, type=Path)
    options = parser.parse_args()
    key = os.environ.get("OPENAI_API_KEY")
    if options.live_model and not key:
        parser.error("Set OPENAI_API_KEY locally before live mode")
    tools = catalog()
    assert len({t["function"]["name"] for t in tools}) == len(tools) == 60
    options.out.mkdir(parents=True, exist_ok=False)
    sizes = [3, 10, 30, 60]
    model = options.live_model or "offline"
    bodies = {n: payload(model, tools[:n]) for n in sizes}
    for n, body in bodies.items():
        (options.out / f"request-{n}.json").write_bytes(body)
        print(n, len(body), len(body) - len(bodies[3]))
    if not options.live_model:
        return
    rng = random.Random(5)
    with (options.out / "observations.jsonl").open("x") as log:
        for block in range(3):
            for n in rng.sample(sizes, len(sizes)):
                req = urllib.request.Request("https://api.openai.com/v1/chat/completions",
                    data=bodies[n], headers={"Authorization": f"Bearer {key}",
                                              "Content-Type": "application/json"})
                start = time.monotonic()
                with urllib.request.urlopen(req, timeout=60) as response:
                    result = json.load(response)
                elapsed = time.monotonic() - start
                row = dict(block=block, tools=n, elapsed_s=elapsed, response=result,
                           correct=score(result["choices"][0]["message"]))
                print(json.dumps(row), file=log, flush=True)


if __name__ == "__main__":
    run()
