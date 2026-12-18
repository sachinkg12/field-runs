#!/usr/bin/env python3
"""Verify a live journal offline and summarize the recorded usage for each task."""
import argparse
from collections import defaultdict
from decimal import Decimal as D
import json
from pathlib import Path

MODEL = "claude-sonnet-5-5"
OPUS_MODEL = "claude-opus-5-5"
CLAUDE_MODELS = (MODEL, OPUS_MODEL)
OPENAI_MODEL = "gpt-6.1-sol"
MAX_OUTPUT = 768
PRICES = dict(input_tokens=D("2"), output_tokens=D("10"),
              cache_creation_input_tokens=D("2.50"), cache_read_input_tokens=D("0.10"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cost(usage):
    require(all(type(usage.get(name)) is int and usage[name] >= 0 for name in PRICES),
            "Incomplete provider usage")
    writes = usage.get("cache_creation")
    if writes is not None:
        require(writes.get("ephemeral_1h_input_tokens") == 0
                and writes.get("ephemeral_5m_input_tokens") == usage["cache_creation_input_tokens"],
                "Cache write breakdown does not match the five-minute policy")
    require(sum(usage[name] for name in PRICES if name != "output_tokens") <= 1_000_000
            and usage["output_tokens"] <= MAX_OUTPUT, "Provider returned usage outside configured limits")
    return sum(D(usage[name]) * price for name, price in PRICES.items()) / D(1_000_000)


def response_content(body):
    if body["model"] in CLAUDE_MODELS:
        return [(block["name"], block["input"]) for block in body["content"] if block.get("type") == "tool_use"], [
            block["text"] for block in body["content"] if block.get("type") == "text"]
    return [(item["name"], json.loads(item["arguments"])) for item in body["output"] if item["type"] == "function_call"], [
        part["text"] for item in body["output"] if item["type"] == "message"
        for part in item["content"] if part["type"] == "output_text"]


def provider_usage(body):
    usage = body["usage"]
    if body["model"] in CLAUDE_MODELS:
        return usage, cost(usage) * (2 if body["model"] == OPUS_MODEL else 1)
    require(body["model"] == OPENAI_MODEL and body["service_tier"] == "default", "Incorrect OpenAI model or price tier")
    detail = usage["input_tokens_details"]
    read, write = detail["cached_tokens"], detail["cache_write_tokens"]
    writes = detail.get("cache_write_tokens_details") or {}
    require(all(type(amount) is int and amount >= 0 for amount in (read, write))
            and writes.get("ttl_30m_tokens", 0) == write and writes.get("ttl_12h_tokens", 0) == 0,
            "Unexpected OpenAI cache write breakdown")
    inp, out = usage["input_tokens"], usage["output_tokens"]
    require(type(inp) is int and type(out) is int and read + write <= inp <= 1_050_000
            and 0 <= out <= MAX_OUTPUT and usage["total_tokens"] == inp + out, "Invalid OpenAI usage")
    long_context = inp > 272_000
    rates = (D(4), D(".20"), D(5), D(15)) if long_context else (D(2), D(".10"), D("2.50"), D(10))
    counts = (inp - read - write, read, write, out)
    estimated = sum(count * rate for count, rate in zip(counts, rates, strict=True)) / D(1_000_000)
    return {"input_tokens": inp - read - write, "output_tokens": out, "cache_creation_input_tokens": write,
            "cache_read_input_tokens": read}, estimated


def request_policy(request, trial):
    if request["model"] in CLAUDE_MODELS:
        return request["max_tokens"] == MAX_OUTPUT and has_field(request, "cache_control") == trial["cache"]
    marked = has_field(request, "prompt_cache_breakpoint")
    if trial["cache"]:
        lead = request["input"][0]
        if (lead.get("role") != "developer"
                or lead["content"][0].get("prompt_cache_breakpoint", {}).get("mode") != "explicit"
                or request["prompt_cache_key"] not in lead["content"][0]["text"]):
            return False
    return (request["model"] == OPENAI_MODEL and marked == trial["cache"]
            and request["max_output_tokens"] == MAX_OUTPUT and request["store"] is False
            and request["parallel_tool_calls"] is False and request["service_tier"] == "default"
            and request["reasoning"]["effort"] == "low" and request["prompt_cache_options"]["mode"] == "explicit"
            and all(tool["type"] == "function" for tool in request["tools"]))


def has_field(node, field):
    if isinstance(node, dict):
        return field in node or any(has_field(value, field) for value in node.values())
    if isinstance(node, list):
        return any(has_field(value, field) for value in node)
    return False


def phase_for(trial):
    if trial["cache"]:
        require(trial["size"] == 100 and trial["task"] in ("direct-compressor", "chained-pump")
                and trial["batch"] == trial["repeat"] and trial["position"] in (0, 1)
                and trial["coldFirst"] == (trial["position"] == 0), "Invalid cache trial")
        return "cache"
    require(trial["size"] in (30, 100) and trial["position"] in (0, 1, 2)
            and trial["batch"] == -1 and not trial["coldFirst"], "Invalid cache-off trial")
    return "initial" if trial["repeat"] == 0 else "repeat"


def review(path):
    trials, requests, completed = {}, {}, {}
    outcomes = []
    response_ids = set()
    for line in path.read_text().splitlines():
        event = json.loads(line, parse_float=D)
        run, event_type = event["run"], event["event"]
        if event_type == "start":
            trial = event["trial"]
            require(run == trial["id"] and run not in trials, f"Duplicate or invalid trial: {run}")
            require(phase_for(trial) == trial["phase"] and trial["method"] in ("all", "keyword", "search")
                    and trial["repeat"] in (0, 1, 2), f"Out-of-plan trial: {run}")
            trials[run] = trial
            continue

        require(run in trials and run not in completed, f"Event outside active trial: {run}")
        trial = trials[run]
        if event_type == "complete":
            result = event["result"]
            require((result["task"], result["method"], result["catalogSize"], result["caching"]) ==
                    (trial["task"], trial["method"], trial["size"], trial["cache"]), "Result identity mismatch")
            group = [requests[run, number] for number in range(1, result["requests"] + 1)]
            require(group and len(group) == sum(name == run for name, _ in requests)
                    and all("cost" in item for item in group), f"Incomplete provider evidence: {run}")
            emitted = (call for item in group for call in response_content(item["body"])[0])
            for call in result["calls"]:
                require(any(name == call["name"] and args == call["arguments"] for name, args in emitted),
                        f"Application call missing from provider trace: {run}")
            final_blocks = response_content(group[-1]["body"])[1]
            if len(final_blocks) == 1:
                require(final_blocks[0] == result["answer"], f"Final answer differs from provider response: {run}")
            completed[run] = result
            fields = {name: sum(item["usage"][name] for item in group) for name in PRICES}
            outcomes.append({**trial, **fields, "success": result["grade"]["correct"],
                             "grade": result["grade"]["category"], "requests": len(group),
                             "usd": str(sum(item["cost"] for item in group)),
                             "elapsed_ms": result["elapsedMillis"]})
            continue
        if event_type == "interrupted":
            continue

        number = event["number"]
        key = run, number
        if event_type == "reserve":
            require(key not in requests and 1 <= number <= 12, f"Invalid request ID: {key}")
            request = event["request"]
            require(request_policy(request, trial), f"Request configuration mismatch: {key}")
            requests[key] = {"reserve": D(str(event["usd"])), "model": request["model"]}
        elif event_type == "provider-response":
            item = requests[key]
            require("response" not in item, f"Duplicate response: {key}")
            item["response"] = event["status"]
            if event["status"] == 200:
                body = event["response"]
                require(body["model"] == item["model"] and body["id"] not in response_ids,
                        "Duplicate response ID or incorrect model")
                response_ids.add(body["id"])
                usage, estimated = provider_usage(body)
                item["body"] = body
                item["usage"] = usage
                item["expected"] = estimated
                require(trial["cache"] or
                        usage["cache_creation_input_tokens"] == usage["cache_read_input_tokens"] == 0,
                        "Cache usage in cache-off trial")
                require(not trial["coldFirst"] or number != 1 or usage["cache_read_input_tokens"] == 0,
                        "Cache read in a batch declared cold")
        elif event_type == "settle":
            item = requests[key]
            actual = D(str(event["usd"]))
            require("cost" not in item and item.get("expected") == actual and actual <= item["reserve"],
                    f"Provider usage and settlement differ: {key}")
            item["cost"] = actual
        else:
            raise ValueError(f"Unknown event {event_type}")

    groups = defaultdict(list)
    for result in outcomes:
        groups[result["task"], result["size"], result["method"], result["cache"]].append(result)
    ranges = []
    for (task, size, method, cache), rows in sorted(groups.items()):
        costs = [D(r["usd"]) for r in rows]
        ranges.append(dict(task=task, size=size, method=method, cache=cache, tasks=len(rows),
                           correct=sum(row["success"] for row in rows),
                           usd_range=[str(min(costs)), str(max(costs))]))
    return {
        "models": sorted({r["model"] for r in requests.values()}),
        "attempted": len(trials), "completed": len(completed), "requests": len(requests),
        "usd": str(sum((r.get("cost", D(0)) for r in requests.values()), D(0))),
        "unresolved_usd": str(sum((r["reserve"] for r in requests.values() if "cost" not in r), D(0))),
        "tasks": outcomes, "ranges": ranges,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    result = review(args.journal)
    print(json.dumps(result, indent=2))
    if D(result["unresolved_usd"]):
        raise SystemExit("At least one request has an unresolved allowance reservation")


if __name__ == "__main__":
    main()
