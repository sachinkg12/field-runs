#!/usr/bin/env python3
"""Run and grade the paired offline cases. The application receives no answer key."""

import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path

from application import (
    EvidenceLookup, EvidenceScopedSearch, LocalTools, OrdinarySearch, RefinedOrdinarySearch, Tool,
    inspection_target, matches_equipment, run,
)


ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT / "results" / "offline.json"


def load(name):
    return json.loads((ROOT / "fixtures" / name).read_text())


def run_cases(retries):
    world = load("worlds.json")
    catalog = tuple(Tool(**entry) for entry in load("catalog.json"))
    outputs = []
    for case in world["cases"]:
        for retry in retries:
            tools = LocalTools(catalog, world["records"] | case["changes"])
            result = run(world["question"], EvidenceLookup(tools, retry))
            outputs.append(dict(case=case["id"], mode=retry.name, outcome=result, trace=tools.trace))
    return dict(question=world["question"], catalog=[asdict(tool) for tool in catalog], cases=outputs)


def evidence_supports(row, catalog, question):
    result = row["outcome"]
    completed = [step for step in row["trace"] if step["operation"] == "call"]
    roles = {tool["name"]: tool["capability"] for tool in catalog}
    by_role = {
        role: [record for call in completed if roles[call["tool"]] == role for record in call["returned"]]
        for role in ("inventory", "assignment", "installation", "approval")
    }
    location, equipment = inspection_target(question)
    inventory = {record["asset_id"] for record in by_role["inventory"]
                 if record["location"] == location and matches_equipment(record, equipment)}
    assigned = {record["asset_id"] for record in by_role["assignment"] if record["location"] == location}
    selected = inventory if len(inventory) == 1 else assigned & inventory
    if len(selected) != 1:
        return False
    asset_id = next(iter(selected))
    installation = [record for record in by_role["installation"] if record["asset_id"] == asset_id]
    if not installation or any(record != installation[0] for record in installation[1:]):
        return False
    installed = installation[0]
    revisions = ({installed["current"]} if installed["current"] else
                 set(installed["possible"]) if installed["revision_set_complete"] else set())
    approved = [
        record for record in by_role["approval"] if record.get("status") == "approved"
        and record["asset_id"] == asset_id
        and record.get("reference") in result["approval_sources"]
    ]
    matches = [
        manual
        for call in completed if roles[call["tool"]] == "manual"
        for manual in call["returned"]
        if manual["instruction"] == result["instruction"]
        and any(all(manual[field] == record[field] for field in ("asset_id", "revision", "document_id"))
                and call["source"] == record.get("document_source")
                for record in approved)
        and manual["document_id"] in result["sources"]
    ]
    return (bool(revisions) and revisions == {record["revision"] for record in matches}
            and set(result["sources"]) == {record["document_id"] for record in matches}
            and set(result["approval_sources"]) == {record["reference"] for record in approved})


def grade(row, expected, catalog, question):
    result = row["outcome"]
    if result["status"] == "answer":
        return ("verified_answer" if expected["decision"] == "answer" and evidence_supports(row, catalog, question)
                and result["instruction"] == expected["instruction"]
                and sorted(result["sources"]) == sorted(expected["documents"])
                else "incorrect_or_unsupported_answer")
    if result["status"] == "ask":
        return ("needed_question" if expected["decision"] == "ask"
                and result["required_fact"] == expected["required_fact"]
                else "unnecessary_or_wrong_question")
    return ("correct_deferral" if expected["decision"] == "defer" and result["reason"] == expected["reason"]
            and any(step["operation"] == "call" for step in row["trace"])
            else "unresolved")


def evaluate(report, answer_key):
    if set(answer_key) != {row["case"] for row in report["cases"]}:
        raise ValueError("The cases and independent answer key do not match")
    summary = {
        mode: Counter(verified_answer=0, incorrect_or_unsupported_answer=0, needed_question=0,
                      unnecessary_or_wrong_question=0, correct_deferral=0, unresolved=0,
                      search_calls=0, tool_calls=0)
        for mode in dict.fromkeys(row["mode"] for row in report["cases"])
    }
    for row in report["cases"]:
        row["grade"] = grade(row, answer_key[row["case"]], report["catalog"], report["question"])
        totals = summary[row["mode"]]
        totals[row["grade"]] += 1
        for step in row["trace"]:
            totals["search_calls" if step["operation"] == "search" else "tool_calls"] += 1
    report["summary"] = summary
    return report


def compare():
    report = run_cases((OrdinarySearch(), RefinedOrdinarySearch(), EvidenceScopedSearch()))
    answer_key = load("answer-key.json")
    evaluate(report, answer_key)
    wider = evaluate(run_cases((OrdinarySearch(page_limit=4),)), answer_key)
    report["ordinary_four_page_control"] = dict(summary=wider["summary"]["ordinary"], cases=wider["cases"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Compare to the saved result byte for byte")
    parser.add_argument("--output", type=Path, help="Write the full result and step-by-step traces")
    args = parser.parse_args()
    report = compare()
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.verify and REFERENCE.read_text() != rendered:
        parser.exit(1, "Recorded offline result differs from the current run.\n")
    if args.output:
        args.output.write_text(rendered)
    print(json.dumps(report["summary"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
