"""Recompute charges, correctness, tool visibility and archive selection from recorded evidence."""
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path
import argparse
import json

from pump import Catalog, MODEL, baseline, digest, json_lines, require, response_content, review, schedule, score, verify_wire


def arguments_and_receipts(body, following):
    if body["model"] == MODEL:
        tool_use = [(b["id"], b["name"], b["input"]) for b in body["content"] if b["type"] == "tool_use"]
        results = {b["tool_use_id"]: b["content"] for m in following["messages"]
                   for b in m["content"] if isinstance(b, dict) and b["type"] == "tool_result"}
    else:
        tool_use = [(b["call_id"], b["name"], json.loads(b["arguments"])) for b in body["output"]
                    if b["type"] == "function_call"]
        results = {b["call_id"]: b["output"] for b in following["input"] if b["type"] == "function_call_output"}
    return [(name, args, results[ident]) for ident, name, args in tool_use]


def text_receipt(result):
    if isinstance(result, list) and len(result) == 1 and result[0].get("type") == "text":
        return result[0]["text"]
    return result


def langchain(catalog, directory, policy, baseline_cost):
    ledger = review(directory / "live.ndjson")
    manifest = json.loads((directory / "manifest.json").read_text())
    require(D(manifest["baseline_usd"]) == baseline_cost and D(ledger["unresolved_usd"]) == 0,
            "Wrong baseline or unresolved reservation")
    require(all(digest(directory / name) == expected for name, expected in manifest["source_hashes"].items()),
            "A recorded source file was changed")
    expected = list(schedule())
    require([(m, t) for m, t in manifest["schedule"]] == expected, "Wrong planned schedule")
    require((ledger["attempted"], ledger["completed"]) == (len(expected), len(expected)),
            "Incomplete LangChain schedule")
    requests, responses, events = defaultdict(dict), defaultdict(dict), []
    totals = {r["id"]: r for r in ledger["tasks"]}
    rows = []
    seen_ids = set()
    first = []
    tools = {t["name"]: t for t in catalog.definitions["tools"]}
    task = catalog.definitions["task"]
    for event in json_lines(directory / "live.ndjson"):
        rid = event["run"]
        match event["event"]:
            case "start":
                events.append(event["trial"])
            case "reserve":
                requests[rid][event["number"]] = event["request"]
            case "provider-response":
                body = event["response"]
                require(body["id"] not in seen_ids and event["status"] == 200, "Duplicate or failed request")
                seen_ids.add(body["id"])
                responses[rid][event["number"]] = body
            case "interrupted":
                raise ValueError(f"Interrupted task: {rid}")
            case "complete":
                run = totals[rid]
                saved = event["result"]
                model = requests[rid][1]["model"]
                first.append((model, rid))
                exposed, calls, searches = set(), [], []
                for n in range(1, run["requests"] + 1):
                    request = requests[rid][n]
                    verify_wire(request, model)
                    require(request["model"] == model, "Model changed mid-task")
                    names = {t["name"] for t in request["tools"]}
                    exposed.update(names & tools.keys())
                    for definition in request["tools"]:
                        name = definition["name"]
                        if name in tools:
                            require(definition["description"] == tools[name]["description"], "Tool description changed")
                            schema = definition.get("input_schema", definition.get("parameters"))
                            fixture = json.loads(tools[name]["schema"])
                            if model == MODEL and "additionalProperties" not in schema:
                                fixture.pop("additionalProperties")
                            require(schema == fixture, f"Tool schema differs: {name}")
                    if n == 1:
                        require(names == ({"tool_search"} if run["method"] == "search" else set(tools)),
                                "Wrong initial tool visibility")
                        field = "messages" if model == MODEL else "input"
                        entries = request[field]
                        instruction = request["system"] if model == MODEL else next(
                            x["content"] for x in entries if x["role"] in ("developer", "system"))
                        if isinstance(instruction, list):
                            instruction = "".join(x["text"] for x in instruction if "text" in x)
                        require(instruction == policy and task["question"] in json.dumps(entries[-1]),
                                "The model's initial instructions or question differ")
                    if n == run["requests"]:
                        final_calls, answer = response_content(responses[rid][n])
                        require(not final_calls and "".join(answer) == saved["answer"], "Invalid final response evidence")
                        continue
                    following = requests[rid][n + 1]
                    for name, args, receipt in arguments_and_receipts(responses[rid][n], following):
                        receipt = text_receipt(receipt)
                        if name == "tool_search":
                            new_names = {t["name"] for t in following["tools"]} - names
                            searches.append({"request": n, "query": args["query"], "receipt": receipt,
                                             "new_tools": sorted(new_names)})
                        elif name in tools:
                            offered = name in names
                            expected_result = (catalog.request({"name": name, "arguments": args}) if offered
                                               else {"ok": False, "error": "Tool was absent from the current model request. Search for it first."})
                            call = {"name": name, "kind": tools[name]["kind"], "arguments": args, "result": expected_result,
                                    "offered": offered}
                            require(json.loads(receipt) == call["result"], f"Provider tool result differs: {rid} {name}")
                            calls.append(call)
                require(calls == saved["calls"], f"Calls differ from raw response evidence: {rid}")
                require(set(saved["offeredToolKinds"]) == exposed, "Catalog visibility differs")
                grades = score(task, saved["answer"], calls)
                require(grades["raw_correct"] == saved["grade"]["correct"], "Raw grade differs")
                rows.append(dict(run, **grades, model=model, source=rid, searches=searches,
                                 approved_offered=task["requiredTools"][-1] in exposed, calls=calls))
    require(events == [t for _, t in expected] and first == [(m, t["id"]) for m, t in expected],
            "Actual order differs from planned order")
    require({r["model"] for r in rows} == {m for m, _ in expected}, "Wrong provider set")
    total = D(ledger["usd"]) + baseline_cost + D(manifest["prior_langchain_usd"])
    require(total <= D(manifest["cap_usd"]), "Shared study cap exceeded")
    return rows, D(ledger["usd"]), total


def summary(model, method, rows):
    group = [r for r in rows if r["model"] == model and r["method"] == method]
    require(len(group) == 3, "Wrong number of repeats")
    usd = sum(D(r["usd"]) for r in group)
    return {"correct": sum(r["content_correct"] for r in group), "raw_correct": sum(r["raw_correct"] for r in group),
            "called_archive": sum(r["called_archive"] for r in group), "cited_archive": sum(r["cited_archive"] for r in group),
            "requests": sum(r["requests"] for r in group), "usd": str(usd),
            "input_tokens": sum(r["input_tokens"] for r in group), "output_tokens": sum(r["output_tokens"] for r in group)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    with Catalog() as catalog:
        spring, policy, baseline_cost = baseline(catalog)
        python, additional, overall = langchain(catalog, args.directory, policy, baseline_cost)
    spring_rows = [row for rows in spring.values() for row in rows]
    comparison = [{"model": model, "mode": mode, "spring": summary(model, mode, spring_rows),
                   "langchain": summary(model, mode, python)} for model in spring for mode in ("all", "search")]
    result = dict(spring_usd=str(baseline_cost), langchain_usd=str(additional), overall_usd=str(overall),
                  comparison=comparison, langchain_runs=python, spring_runs=spring_rows)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
