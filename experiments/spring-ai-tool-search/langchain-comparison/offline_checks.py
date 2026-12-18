"""Exercise both real LangChain adapters against scripted HTTP replies, with no network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json

import httpx2 as httpx

from compare import langchain
from pump import (Catalog, CLAUDE_MODELS, FOLDERS, Journal, MODEL, execute, json_lines, local_policy, schedule, score)

INVENTORY = "find_centrifugal_pump_inventory"
APPROVED = "get_centrifugal_pump_inspection"
ARCHIVE = "get_centrifugal_pump_archived_inspection"
SEARCH = "tool_search"


def scripted_responses(model, desired, archive_answer, expected, result_policy, *, run, hidden=False):
    actions = ([(SEARCH, {"query": INVENTORY}), (INVENTORY, {"location": "Building A"}),
                (SEARCH, {"query": desired}), (desired, {"revision": "R4"})]
               if desired == ARCHIVE else [(INVENTORY, {"location": "Building A"}), (desired, {"revision": "R4"})])
    index = 0
    bodies = []

    def handler(request):
        nonlocal index
        payload = json.loads(request.content)
        body = {"id": f"offline_{run}_{index}", "model": model}
        if model in CLAUDE_MODELS:
            body.update(type="message", role="assistant", stop_sequence=None,
                        usage={"input_tokens": 100, "output_tokens": 15,
                               "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0})
        else:
            body.update(object="response", status="completed", created_at=0, service_tier="default",
                        usage={"input_tokens": 100, "output_tokens": 15, "total_tokens": 115,
                               "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                               "output_tokens_details": {"reasoning_tokens": 0}})
        bodies.append(payload)
        if index == 0:
            first = [tool["name"] for tool in payload["tools"]]
            assert first == [SEARCH] if desired == ARCHIVE or hidden else len(first) == 100
            messages = payload["messages"] if model in CLAUDE_MODELS else payload["input"]
            assert messages[-1]["role"] == "user"
            assert expected["question"] in json.dumps(messages[-1])
            assert result_policy.splitlines()[0] in json.dumps(payload)
        if index < len(actions):
            name, args = actions[index]
            assert (name in [tool["name"] for tool in payload["tools"]]) != hidden, (index, name, payload["tools"])
            call_id = f"toolu_{index}"
            if model in CLAUDE_MODELS:
                body["content"] = [{"type": "tool_use", "id": call_id, "name": name, "input": args}]
                body["stop_reason"] = "tool_use"
            else:
                body["output"] = [{"type": "function_call", "id": f"fc_{index}", "call_id": call_id,
                                   "name": name, "arguments": json.dumps(args), "status": "completed"}]
        else:
            answer = json.dumps({k: (archive_answer if desired == ARCHIVE else expected)[k]
                                 for k in ("answer", "source", "revision")})
            if model in CLAUDE_MODELS:
                body["content"] = [{"type": "text", "text": "```json\n" + answer + "\n```"}]
                body["stop_reason"] = "end_turn"
            else:
                body["output"] = [{"type": "message", "role": "assistant", "id": "msg_end", "status": "completed",
                                   "content": [{"type": "output_text", "text": answer, "annotations": []}]}]
        index += 1
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler), bodies


def main():
    with Catalog() as catalog, TemporaryDirectory() as temp:
        policy = local_policy()
        spent = 0
        gold = catalog.definitions["task"]
        archived = catalog.request({"name": ARCHIVE, "arguments": {"revision": "R4"}})
        assert archived["source"].endswith("/archived_inspection")
        assert not catalog.request({"name": APPROVED, "arguments": {"revision": "R9"}})["ok"]
        folder = Path(temp)
        path = folder / "live.ndjson"
        journal = Journal(path, spent)
        for model, trial in schedule():
            is_search = trial["method"] == "search"
            test_transport, bodies = scripted_responses(model, ARCHIVE if is_search else APPROVED,
                                                         archived, gold, policy, run=trial["id"])
            try:
                result = execute(catalog, policy, model, trial, journal, test_transport, "offline-test-key")
            except Exception:
                for event in json_lines(path):
                    if event["event"] == "reserve":
                        body = event["request"]
                        print("Wire options", {k: v for k, v in body.items() if k not in ("tools", "messages", "input")})
                raise
            grades = score(gold, result["answer"], result["calls"])
            assert grades["content_correct"] == (not is_search)
            assert grades["raw_correct"] == (not is_search and model != MODEL)
            assert grades["called_archive"] == grades["cited_archive"] == is_search
            assert [call["name"] for call in result["calls"]] == [INVENTORY, ARCHIVE if is_search else APPROVED]
            assert len(bodies) == (5 if is_search else 3)
            assert journal.spent > spent and not journal.outstanding
            print("Offline OK", trial["id"])

        (folder / "manifest.json").write_text(json.dumps(
            {"baseline_usd": str(spent), "prior_langchain_usd": "0", "cap_usd": "100",
             "source_hashes": {}, "schedule": list(schedule())}))
        audited, _, _ = langchain(catalog, folder, policy, spent)
        assert len(audited) == 12

        for model in FOLDERS:
            trial = next(t for m, t in schedule() if m == model and t["method"] == "search")
            transport, _ = scripted_responses(model, APPROVED, archived, gold, policy, run="hidden", hidden=True)
            result = execute(catalog, policy, model, trial, Journal(folder / f"hidden-{model}"),
                             transport, "offline-test-key")
            assert all(not c["offered"] and not c["result"]["ok"] for c in result["calls"])
            assert not score(gold, result["answer"], result["calls"])["content_correct"]

        # Reproduce the no-network spend guard using a counted transport.
        m, trial = next(iter(schedule()))
        transport, bodies = scripted_responses(m, APPROVED, archived, gold, policy, run="guard")
        try:
            execute(catalog, policy, m, trial, Journal(Path(temp) / "guard", cap=0), transport, "offline-test-key")
        except Exception as error:
            while error.__cause__ is not None:
                error = error.__cause__
            assert "cap would be exceeded" in str(error)
        else:
            raise AssertionError("Spend cap allowed a request")
        assert not bodies


if __name__ == "__main__":
    main()
