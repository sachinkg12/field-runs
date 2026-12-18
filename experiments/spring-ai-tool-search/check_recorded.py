"""Recalculate the shared server comparison from the released per-run records."""
from collections import Counter
from decimal import Decimal
from itertools import product
import json
from pathlib import Path

from grading import score
from review import MODEL, OPENAI_MODEL, OPUS_MODEL, require

PATH = Path(__file__).resolve().parent / "results" / "shared-server"
RATES = {MODEL: (2, 10), OPENAI_MODEL: (2, 10), OPUS_MODEL: (4, 20)}


def load(name):
    return json.loads((PATH / name).read_text(encoding="utf-8"))


def check():
    rows = load("runs.json")
    expected = load("expected.json")
    expected_slots = Counter(product(RATES, ("spring-ai", "langchain"), ("all", "search"), range(3)))
    slots = Counter((row["model"], row["framework"], row["mode"], row["repeat"]) for row in rows)
    require(slots == expected_slots, "Each model, client, and mode needs three distinct trials")
    totals = {mode: {"runs": 0, "correct": 0, "usd": Decimal(0)} for mode in ("all", "search")}
    for row in rows:
        grade = score(expected, row["answer"], row["tool_results"])
        require(grade["content_correct"] == row["correct"], "Stored answer grade differs")
        require(row["mode"] == "search" or row["approved_tool_offered"], "Incomplete full catalog")
        require(row["correct"] == row["approved_tool_offered"], "Approved tool visibility differs")
        cost = Decimal(0)
        for usage in row["usage_per_request"]:
            require(all(type(usage[field]) is int and usage[field] >= 0
                        for field in ("input_tokens", "output_tokens")), "Invalid per-request token count")
            require(usage["cache_read_input_tokens"] == usage["cache_creation_input_tokens"] == 0,
                    "Cache activity in uncached run")
            default = RATES[row["model"]]
            long_context = row["model"] == OPENAI_MODEL and usage["input_tokens"] > 272_000
            require(usage["long_context"] == long_context, "Wrong context pricing tier")
            input_rate, output_rate = (4, 15) if long_context else default
            cost += Decimal(usage["input_tokens"] * input_rate + usage["output_tokens"] * output_rate) / 1_000_000
        require(row["usage_per_request"] and cost == Decimal(row["estimated_usd"]), "Recorded cost differs")
        result = totals[row["mode"]]
        result["runs"] += 1
        result["correct"] += grade["content_correct"]
        result["usd"] += cost

    trace = load("archived-answer.json")
    run, = (row for row in rows if row["run"] == trace["run"] and row["framework"] == trace["framework"])
    require(run["answer"] == trace["answer"] and run["model"] == trace["model"], "Trace model or answer differs")
    fields = ("ok", "revision", "source", "answer")
    receipts = [{"name": call["name"], "result": {key: call["result"][key] for key in fields if key in call["result"]}}
                for call in trace["tool_calls"]]
    require(run["tool_results"] == receipts, "Trace tool results differ")
    trace_grade = score(expected, trace["answer"], trace["tool_calls"])
    require(trace_grade["cited_archive"] and not trace_grade["content_correct"], "Missing archived answer")
    visible = trace["searches"][-1]["application_tools_in_next_request"]
    require(expected["requiredTools"][-1] not in visible
            and "get_centrifugal_pump_archived_inspection" in visible, "Trace visibility differs")
    require(totals == {
        "all": {"runs": 18, "correct": 18, "usd": Decimal("1.684668")},
        "search": {"runs": 18, "correct": 6, "usd": Decimal("0.506466")},
    }, "Cohort totals differ")
    return totals


if __name__ == "__main__":
    print(json.dumps(check(), indent=2, default=str))
