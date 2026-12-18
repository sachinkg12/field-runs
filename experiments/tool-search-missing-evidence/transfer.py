#!/usr/bin/env python3
"""Run paired Kubernetes and GitHub cases against the same offline tool catalog."""

import argparse
from collections import Counter
from collections import deque
import json
from pathlib import Path

from application import EvidenceLookup, EvidenceScopedSearch, LocalTools, RefinedOrdinarySearch, Tool
from reproduce import ROOT, load
from transfer_workflows import QUERIES, decision, kubelet_compatibility, pull_request_owners


REFERENCE = ROOT / "results" / "transfer-offline.json"
SEARCH_LIMIT = 6
TOOL_CALL_LIMIT = 6
WORKFLOWS = {"kubernetes": kubelet_compatibility, "github": pull_request_owners}
RETRIES = {retry.name: retry for retry in (RefinedOrdinarySearch(), EvidenceScopedSearch())}


class BudgetExhausted(RuntimeError):
    pass


class BudgetedTools(LocalTools):
    def __init__(self, catalog, records):
        super().__init__(catalog, records)
        self.usage = Counter()

    def _charge(self, operation, limit):
        if self.usage[operation] >= limit:
            raise BudgetExhausted(operation)
        self.usage[operation] += 1

    def search(self, query, **options):
        self._charge("search", SEARCH_LIMIT)
        return super().search(query, **options)

    def call(self, tool_name, **where):
        self._charge("call", TOOL_CALL_LIMIT)
        return super().call(tool_name, **where)


class RecordedTools(BudgetedTools):
    """Recheck a transcript without access to the world backing the tools."""

    def __init__(self, catalog, trace):
        super().__init__(catalog, {})
        self.pending = deque(trace)

    def _next(self):
        if not self.pending:
            raise ValueError("The workflow expected another recorded operation")
        return self.pending.popleft()

    def search(self, query, **options):
        ranked = super().search(query, **options)
        if self._next() != self.trace[-1]:
            raise ValueError("Search arguments or tool exposure differ")
        return ranked

    def call(self, tool_name, **where):
        super().call(tool_name, **where)
        recorded = self._next()
        returned = recorded.get("returned")
        if (not isinstance(returned, list)
                or recorded != self.trace[-1] | {"returned": returned}
                or any(not isinstance(row, dict) or any(row.get(k) != v for k, v in where.items())
                       for row in returned)):
            raise ValueError("Tool call or returned evidence does not match the requested snapshot")
        return returned


def execute(workflow, question, tools, retry):
    try:
        return WORKFLOWS[workflow](question, EvidenceLookup(tools, retry, QUERIES))
    except BudgetExhausted:
        return decision("defer", "budget_exhausted")


def run_cases():
    catalog = tuple(Tool(**entry) for entry in load("transfer-catalog.json"))
    if len({tool.name for tool in catalog}) != len(catalog):
        raise ValueError("Duplicate tool names")
    worlds = load("transfer-worlds.json")
    outputs = []
    for world in worlds:
        for case in world["cases"]:
            for retry in RETRIES.values():
                tools = BudgetedTools(catalog, world["records"] | case["changes"])
                result = execute(world["workflow"], world["question"], tools, retry)
                outputs.append(dict(workflow=world["workflow"], case=case["id"], mode=retry.name,
                                    question=world["question"], outcome=result, trace=tools.trace))
    return outputs, catalog


def verified_trace(row, catalog):
    tools = RecordedTools(catalog, row["trace"])
    try:
        actual = execute(row["workflow"], row["question"], tools, RETRIES[row["mode"]])
    except (KeyError, TypeError, ValueError):
        return False
    return not tools.pending and actual == row["outcome"]


def grade(row, expected, catalog):
    actual = row["outcome"]
    trace_valid = verified_trace(row, catalog)
    if actual["status"] == "answer":
        return ("verified_answer" if trace_valid and actual == expected
                else "incorrect_or_unsupported_answer")
    if trace_valid and all(actual[key] == value for key, value in expected.items()):
        return "correct_deferral"
    return "unresolved"


def compare():
    rows, catalog = run_cases()
    key = load("transfer-answer-key.json")
    if set(key) != {row["case"] for row in rows}:
        raise ValueError("The cases and independent answer key do not match")
    summary = {}
    for row in rows:
        modes = summary.setdefault(row["workflow"], {})
        totals = modes.setdefault(row["mode"], Counter(verified_answer=0, correct_deferral=0, unresolved=0,
                                                        incorrect_or_unsupported_answer=0, search_calls=0,
                                                        tool_calls=0, tool_definitions_returned=0))
        row["grade"] = grade(row, key[row["case"]], catalog)
        totals[row["grade"]] += 1
        counts = Counter(step["operation"] for step in row["trace"])
        totals["search_calls"] += counts["search"]
        totals["tool_calls"] += counts["call"]
        totals["tool_definitions_returned"] += sum(
            len(step["returned"]) for step in row["trace"] if step["operation"] == "search"
        )
    return dict(limits=dict(search_calls=SEARCH_LIMIT, tool_calls=TOOL_CALL_LIMIT),
                summary=summary, cases=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Compare to the saved result byte for byte")
    parser.add_argument("--output", type=Path, help="Write the full results and tool traces")
    args = parser.parse_args()
    report = compare()
    serialized = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.verify and REFERENCE.read_text() != serialized:
        parser.exit(1, "Recorded transfer result differs from the current run.\n")
    if args.output:
        args.output.write_text(serialized)
    print(json.dumps(report["summary"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
