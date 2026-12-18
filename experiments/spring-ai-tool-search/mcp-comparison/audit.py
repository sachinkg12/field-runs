"""Compare live model calls with the one MCP server's record of tool calls."""
import argparse
from collections import defaultdict
from decimal import Decimal as D
import json
from pathlib import Path

from run import HERE, PROTOCOL, ROOT, assignments
from pump import Catalog, OPUS_MODEL, baseline, digest, json_lines, require, review, score
from compare import langchain, summary


def collect(directory, entries, task, plan, server):
    evidence = directory / "live.ndjson"
    ledger = review(evidence)
    expected = [(m, t) for f, m, t in plan if f == directory.name]
    require((ledger["attempted"], ledger["completed"], D(ledger["unresolved_usd"])) ==
            (len(expected), len(expected), 0), "Incomplete or unsettled provider record")
    started = []
    model = {}
    offered = defaultdict(set)
    registered = {x["name"]: x for x in entries}
    outcomes = []
    receipt_by_run = {r["id"]: r for r in ledger["tasks"]}

    for event in json_lines(evidence):
        run = event["run"]
        if event["event"] == "start":
            started.append(event["trial"])
        elif event["event"] == "reserve":
            request = event["request"]
            if event["number"] == 1:
                model[run] = request["model"]
                names = {t["name"] for t in request["tools"]}
                mode = receipt_by_run[run]["method"]
                search = "toolSearchTool" if directory.name == "spring-ai" else "tool_search"
                require(names == (set(registered) if mode == "all" else {search}), "Incorrect initial tools")
            for definition in request["tools"]:
                name = definition["name"]
                if name in registered:
                    original = registered[name]
                    schema = json.loads(original["schema"])
                    actual_schema = definition.get("input_schema", definition.get("parameters"))
                    if "additionalProperties" not in actual_schema and model[run].startswith("claude"):
                        schema.pop("additionalProperties")
                    require(definition["description"] == original["description"] and actual_schema == schema,
                            f"Tool definition differs at the model: {name}")
                    offered[run].add(name)
        elif event["event"] == "complete":
            actual = event["result"]
            network = server[directory.name, run]
            discovery = [e for e in network if e["event"] == "tools/list"]
            calls = [e for e in network if e["event"] == "tools/call"]
            require(discovery and all(e["count"] == 100 for e in discovery), f"MCP catalog count differs: {run}")
            require(all(e["protocol"] == PROTOCOL for e in network), f"MCP protocol differs: {run}")
            fields = "name", "arguments", "result"
            executed_calls = [c for c in actual["calls"] if c.get("offered", True)]
            projection = lambda items: [{k: value[k] for k in fields} for value in items]
            require(projection(calls) == projection(executed_calls), f"Server/tool evidence differs: {run}")
            require(offered[run] == set(actual["offeredToolKinds"]), f"Tool visibility differs: {run}")
            result = score(task, actual["answer"], actual["calls"])
            require(bool(actual["grade"]["correct"]) == result["raw_correct"], f"Raw score differs: {run}")
            outcomes.append(dict(receipt_by_run[run], **result, model=model[run], framework=directory.name,
                                 mcp_lists=len(discovery), mcp_calls=len(calls),
                                 approved_offered=task["requiredTools"][-1] in offered[run], answer=actual["answer"],
                                 calls=actual["calls"]))
    require(started == [t for _, t in expected] and all(model[t["id"]] == m for m, t in expected),
            "Model or execution order differs from the schedule")
    return outcomes, D(ledger["usd"])


def run_audit(directory, include_direct=False):
    manifest = json.loads((directory / "manifest.json").read_text())
    opus_only = {model for _, model, _ in manifest["schedule"]} == {OPUS_MODEL}
    plan = list(assignments(opus_only))
    require(manifest["schedule"] == json.loads(json.dumps(plan)), "Planned assignment differs")
    require(all(digest(directory / "source" / name) == digest_ for name, digest_ in manifest["source_hashes"].items()),
            "Evidence source snapshot differs")
    server = defaultdict(list)
    for event in json_lines(directory / "mcp.ndjson"):
        server[event["client"], event["run"]].append(event)
    with Catalog() as catalog:
        if include_direct:
            spring_direct, policy, original_spend = baseline(catalog)
            python_path = ROOT / ".runs/langchain-pump-live-20261217"
            python_direct, _, _ = langchain(catalog, python_path, policy, original_spend)
        source = catalog.definitions
        spring, spring_usd = collect(directory / "spring-ai", source["tools"], source["task"], plan, server)
        python, python_usd = collect(directory / "langchain", source["tools"], source["task"], plan, server)
        prior = D(manifest["prior_usd"])
    require(prior + spring_usd + python_usd <= D(manifest["cap_usd"]), "Shared budget exceeded")
    require({(f, x["id"]) for f, _, x in plan} == {k for k in server if k[1] != "offline"},
            "Server received unexpected benchmark runs")
    summary_rows = [
        dict(model=model, mode=mode, spring_mcp=summary(model, mode, spring),
             langchain_mcp=summary(model, mode, python), **({} if opus_only or not include_direct else {
                 "spring_direct": summary(model, mode, spring_direct[model]),
                 "langchain_direct": summary(model, mode, python_direct)
             }))
        for model in dict.fromkeys(model for _, model, _ in plan) for mode in ("all", "search")
    ]
    return dict(new_usd=str(spring_usd + python_usd), cumulative_usd=str(prior + spring_usd + python_usd),
                protocol=PROTOCOL, summary=summary_rows, mcp_spring=spring, mcp_langchain=python)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--include-direct", action="store_true",
                        help="Also audit the original direct-tool journals, if available locally")
    args = parser.parse_args()
    print(json.dumps(run_audit(args.directory, include_direct=args.include_direct), indent=2))
