"""Grade a pump answer and its supporting tool results."""
import json
import re

FENCE = re.compile(r"\A```(?:json)?[ \t]*\r?\n(.*?)\r?\n```[ \t]*\Z", re.S | re.I)
POLICY_KEYS = ("answer", "source", "revision")


def score(task, text, calls):
    raw = text.strip()
    fence = FENCE.fullmatch(raw)
    try:
        answer = json.loads(fence[1] if fence else raw)
    except json.JSONDecodeError:
        answer = None
    required = task["requiredTools"]
    step = 0
    for call in calls:
        r = call["result"]
        if step == len(required) or call["name"] != required[step] or not r.get("ok") or r.get("revision") != task["revision"]:
            continue
        if step + 1 == len(required) and any(r.get(k) != task[k] for k in ("answer", "source")):
            continue
        step += 1
    correct = isinstance(answer, dict) and all(answer.get(k) == task[k] for k in POLICY_KEYS) and step == len(required)
    archived_sources = [call["result"]["source"] for call in calls if "archived" in call["name"]
                        and call["result"].get("ok") and call["result"].get("revision") == task["revision"]]
    cited_archive = isinstance(answer, dict) and answer.get("source") in archived_sources
    return {"content_correct": correct, "raw_correct": correct and fence is None,
            "called_archive": bool(archived_sources), "cited_archive": cited_archive,
            "source_cited": answer.get("source") if isinstance(answer, dict) else None}
