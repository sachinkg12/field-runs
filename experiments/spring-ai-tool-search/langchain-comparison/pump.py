"""Use LangChain tool search against the unchanged Spring AI pump fixture."""
from decimal import Decimal as D
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import httpx2 as httpx
from langchain.agents import create_agent
from langchain.agents.middleware import ToolSearchMiddleware
from langchain_core.tools import StructuredTool
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from langsmith import tracing_context

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from grading import score
from review import CLAUDE_MODELS, MODEL, OPUS_MODEL, OPENAI_MODEL, has_field, provider_usage, request_policy, response_content, review

FOLDERS = {MODEL: "live-claude-complete-20261217", OPENAI_MODEL: "live-gpt-6-1-sol-complete-20261217"}
ENDPOINTS = {**dict.fromkeys(CLAUDE_MODELS, "https://api.anthropic.com/v1/messages"), OPENAI_MODEL: "https://api.openai.com/v1/responses"}
RESERVE = {MODEL: D("2.50768"), OPUS_MODEL: D("5.01536"), OPENAI_MODEL: D("5.26152")}
CAP = D(100)
MAX_REQUESTS = 12


def require(check, message):
    if not check:
        raise ValueError(message)


def json_lines(path):
    for line in path.read_text().splitlines():
        yield json.loads(line)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Catalog:
    def __enter__(self):
        cp = (ROOT / "target" / "classpath.txt").read_text().strip()
        (ROOT / ".runs").mkdir(exist_ok=True)
        self.build = TemporaryDirectory(prefix="pump-catalog-", dir=ROOT / ".runs")
        try:
            subprocess.run(["javac", "-cp", cp, "-d", self.build.name,
                            str(ROOT / "src/main/java/dev/fieldruns/toolsearch/Catalog.java"),
                            str(HERE / "CatalogBridge.java")], check=True, timeout=30)
            self.process = subprocess.Popen(
                ["java", "--class-path", self.build.name + os.pathsep + cp, "dev.fieldruns.toolsearch.CatalogBridge"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
            )
        except BaseException:
            self.build.cleanup()
            raise
        try:
            self.definitions = self.request({"catalog": True})
        except BaseException:
            self.__exit__()
            raise
        return self

    def request(self, document):
        self.process.stdin.write(json.dumps(document) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Java tool fixture stopped before returning a result")
        return json.loads(line)

    def __exit__(self, *_):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        finally:
            self.process.stdout.close()
            self.build.cleanup()


def local_policy():
    return (HERE / "policy.txt").read_text(encoding="utf-8")


def baseline(catalog):
    """Verify the original journals and return their cache-off pump trials and actual prompt."""
    definitions = catalog.definitions
    schema = {tool["name"]: tool for tool in definitions["tools"]}
    require(len(schema) == len(definitions["tools"]) == 100, "Incorrect tool catalog size")
    report, policy, total = {}, None, D(0)
    for model, name in FOLDERS.items():
        folder = ROOT / ".runs" / name
        frozen = json.loads((folder / "frozen-inputs.json").read_text())
        require(next(t for t in frozen["tasks"] if t["id"] == "chained-pump") == definitions["task"],
                "Java task does not match Spring AI")
        require(frozen["catalogs"]["100"] == [{k: t[k] for k in ("name", "kind")} for t in definitions["tools"]],
                "Java catalog does not match Spring AI")
        manifest = json.loads((folder / "source-hashes.json").read_text())
        for component in ("Catalog", "Experiment", "KeywordIndex"):
            source = f"src/main/java/dev/fieldruns/toolsearch/{component}.java"
            require(digest(folder / "source" / source) == manifest[source], f"Spring source evidence changed: {source}")
            if component == "Catalog":
                require(digest(ROOT / source) == manifest[source], "The current Java tool fixture was changed")
        journal = folder / "live.ndjson"
        ledger = review(journal)
        require(ledger["models"] == [model] and ledger["completed"] == 126
                and D(ledger["unresolved_usd"]) == 0, "Original Spring AI study is incomplete")
        total += D(ledger["usd"])
        rows = {t["id"]: t for t in ledger["tasks"] if t["task"] == "chained-pump"
                and t["size"] == 100 and not t["cache"] and t["method"] in ("all", "search")}
        require(len(rows) == 6, "Missing Spring AI pump conditions")
        spring = {}
        for event in json_lines(journal):
            if event["run"] not in rows:
                continue
            if event["event"] == "complete":
                r = event["result"]
                spring[event["run"]] = dict(rows[event["run"]], **score(definitions["task"], r["answer"], r["calls"]),
                                            source=event["run"], model=model)
            if event["event"] == "reserve" and rows[event["run"]]["method"] == "all" and event["number"] == 1:
                wire = event["request"]
                instruction = wire["system"] if model == MODEL else wire["instructions"]
                messages = wire["messages"] if model == MODEL else wire["input"]
                require(messages[0]["content"] == definitions["task"]["question"], "Spring AI question differs")
                require(policy is None or policy == instruction, "Spring AI base instructions differ")
                policy = instruction
                require({t["name"] for t in wire["tools"]} == set(schema), "Spring AI tools differ")
                for tool in wire["tools"]:
                    original = schema[tool["name"]]
                    fixture = json.loads(original["schema"])
                    if model == MODEL:
                        fixture.pop("additionalProperties")
                    require(tool["description"] == original["description"]
                            and tool.get("input_schema", tool.get("parameters")) == fixture,
                            f"Tool definition mismatch: {tool['name']}")
        require(set(spring) == set(rows), "Missing Spring execution results")
        report[model] = sorted(spring.values(), key=lambda r: (r["method"], r["repeat"]))
    require(policy is not None and total < CAP, "Spring AI baseline is invalid")
    return report, policy, total


class Journal:
    def __init__(self, path, existing=D(0), cap=CAP):
        self.path, self.spent, self.cap = path, existing, cap
        self.outstanding = D(0)
        self.response_ids = set()

    def write(self, **record):
        with self.path.open("a", encoding="utf-8") as writer:
            json.dump(record, writer, ensure_ascii=False, separators=(",", ":"))
            writer.write("\n")
            writer.flush()
            os.fsync(writer.fileno())


class Wire(httpx.BaseTransport):
    """Record and authorize each request at the final boundary before any API call."""
    def __init__(self, model, run, journal, delegate):
        self.model, self.run, self.journal, self.delegate = model, run, journal, delegate
        self.count = 0
        self.offered = set()
        self.current_offered = set()
        self.last_body = None

    def handle_request(self, request):
        require(request.method == "POST" and str(request.url) == ENDPOINTS[self.model], "Unexpected API request")
        require(self.count < MAX_REQUESTS and not self.journal.outstanding, "Blocked by request or reservation limit")
        payload = json.loads(request.content)
        verify_wire(payload, self.model)
        reservation = RESERVE[self.model]
        require(self.journal.spent + reservation <= self.journal.cap, "Shared paid cap would be exceeded")
        self.count += 1
        n = self.count
        self.journal.write(event="reserve", run=self.run, number=n, usd=str(reservation), request=payload)
        self.journal.outstanding = reservation
        self.current_offered = {tool["name"] for tool in payload["tools"]}
        self.offered.update(self.current_offered)
        response = self.delegate.handle_request(request)
        response.read()
        status, body = response.status_code, response.json()
        self.journal.write(event="provider-response", run=self.run, number=n, status=status, response=body)
        require(status == 200, f"Provider returned HTTP {status}, reservation retained for review")
        require(body["model"] == self.model and body["id"] not in self.journal.response_ids,
                "Incorrect model or duplicate response")
        use, charge = provider_usage(body)
        require(0 <= charge <= reservation, "Reported charge exceeds the request reservation")
        self.journal.write(event="settle", run=self.run, number=n, usd=str(charge))
        self.journal.spent += charge
        self.journal.outstanding = D(0)
        self.journal.response_ids.add(body["id"])
        require(use["cache_creation_input_tokens"] == use["cache_read_input_tokens"] == 0,
                "Provider reported cache use in a cache-off task")
        self.last_body = body
        return response

    def close(self):
        self.delegate.close()


def verify_wire(payload, model):
    require(payload["model"] == model and not payload.get("stream") and payload["tools"],
            "Unexpected model request or streaming configuration")
    require(not payload.get("previous_response_id"), "Unexpected previous response or implicit API context")
    require(request_policy(payload, {"cache": False}), "Request caching, tool, or model options differ")
    if model in CLAUDE_MODELS:
        require(payload.get("service_tier") == "standard_only" and payload.get("inference_geo") == "global"
                and payload["output_config"] == {"effort": "low"} and payload["thinking"] == {"type": "adaptive"}
                and payload.get("tool_choice") == {"type": "auto", "disable_parallel_tool_use": True}
                and not has_field(payload, "cache_control"), "Claude options differ from Spring AI")
    else:
        require(payload["prompt_cache_options"] == {"mode": "explicit", "ttl": "30m"}
                and "reasoning.encrypted_content" in payload["include"], "GPT options differ from Spring AI")


def make_model(model, client, key):
    if model in CLAUDE_MODELS:
        return ChatAnthropic(model=model, api_key=key, base_url="https://api.anthropic.com",
                             max_tokens=768, max_retries=0, timeout=50, http_client=client,
                             thinking={"type": "adaptive"}, output_config={"effort": "low"}, inference_geo="global",
                             model_kwargs={"service_tier": "standard_only",
                                           "tool_choice": {"type": "auto", "disable_parallel_tool_use": True}})
    return ChatOpenAI(model=model, api_key=key, base_url="https://api.openai.com/v1", use_responses_api=True,
                      max_tokens=768, max_retries=0, timeout=50, http_client=client, store=False,
                      reasoning={"effort": "low"}, include=["reasoning.encrypted_content"], service_tier="default",
                      model_kwargs={"parallel_tool_calls": False},
                      extra_body={"prompt_cache_options": {"mode": "explicit", "ttl": "30m"}})


def build_tools(catalog, calls, wire):
    def build(definition):
        name = definition["name"]

        def call(**arguments):
            exposed = name in wire.current_offered
            result = (catalog.request({"name": name, "arguments": arguments}) if exposed
                      else {"ok": False, "error": "Tool was absent from the current model request. Search for it first."})
            calls.append({"name": name, "kind": definition["kind"], "arguments": arguments, "result": result,
                          "offered": exposed})
            return json.dumps(result, ensure_ascii=False, separators=(",", ":"))

        return StructuredTool.from_function(
            call, name=name, description=definition["description"],
            args_schema=json.loads(definition["schema"]), infer_schema=False,
        )

    return [build(definition) for definition in catalog.definitions["tools"]]


def execute(catalog, policy, model, trial, journal, delegate, key):
    calls = []
    task = catalog.definitions["task"]
    wire = Wire(model, trial["id"], journal, delegate)
    tool_list = build_tools(catalog, calls, wire)
    middleware = [ToolSearchMiddleware(searchable_tools=[t.name for t in tool_list])] if trial["method"] == "search" else []
    journal.write(event="start", run=trial["id"], trial=trial)
    try:
        with httpx.Client(transport=wire, timeout=50, trust_env=False) as client, tracing_context(enabled=False):
            agent = create_agent(make_model(model, client, key), tool_list, system_prompt=policy, middleware=middleware)
            started = perf_counter_ns()
            agent.invoke({"messages": [{"role": "user", "content": task["question"]}]}, config={"recursion_limit": 36})
            elapsed = (perf_counter_ns() - started) // 1_000_000
        require(wire.last_body is not None, "The agent made no model request")
        final_calls, text = response_content(wire.last_body)
        require(not final_calls, "Agent stopped with an outstanding tool call")
        answer = "".join(text)
        result = {"task": task["id"], "method": trial["method"], "catalogSize": 100, "caching": False,
                  "requests": wire.count, "calls": calls, "answer": answer, "elapsedMillis": elapsed,
                  "grade": {"correct": score(task, answer, calls)["raw_correct"], "category": "scored-offline"},
                  "offeredToolKinds": {t["name"]: t["kind"] for t in catalog.definitions["tools"] if t["name"] in wire.offered}}
        journal.write(event="complete", run=trial["id"], result=result)
        return result
    except BaseException as error:
        journal.write(event="interrupted", run=trial["id"], error=type(error).__name__)
        raise


def schedule():
    for repeat in range(3):
        for i, model in enumerate(FOLDERS):
            methods = ("all", "search") if (repeat + i) % 2 == 0 else ("search", "all")
            for position, method in enumerate(methods):
                phase = "initial" if repeat == 0 else "repeat"
                provider = "claude" if model == MODEL else "gpt"
                yield model, dict(id=f"{phase}-100-chained-pump-{method}-{repeat}-{provider}", phase=phase, task="chained-pump",
                                  size=100, method=method, repeat=repeat, position=position, cache=False,
                                  batch=-1, coldFirst=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Opt into paid model calls")
    parser.add_argument("--staged", type=Path, required=True)
    parser.add_argument("--approved-usd", type=D)
    opts = parser.parse_args()
    with Catalog() as catalog:
        spring, policy, spent = baseline(catalog)
        if not opts.live:
            print(json.dumps({"spring": spring, "prior_usd": str(spent)}, indent=2))
            return
        require(opts.approved_usd is not None and opts.approved_usd.is_finite()
                and spent < opts.approved_usd <= CAP, "Set a shared spending cap inclusive of prior Spring AI runs")
        keys = {MODEL: os.environ["ANTHROPIC_API_KEY"], OPENAI_MODEL: os.environ["OPENAI_API_KEY"]}
        out = opts.staged.resolve()
        require(out.is_relative_to(ROOT / ".runs"), "Run evidence must be kept in the ignored .runs directory")
        require(out.parent == ROOT / ".runs" and out.name.startswith("langchain-pump-live-"),
                "Use .runs/langchain-pump-live-<label> for every paid attempt")
        with (ROOT / ".runs" / "langchain-pump.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            prior = D(0)
            for evidence in sorted((ROOT / ".runs").glob("langchain-pump-live-*/live.ndjson")):
                previous = review(evidence)
                require(D(previous["unresolved_usd"]) == 0, "An earlier paid attempt still has a reservation")
                require(previous["completed"] != 12, "A completed pump comparison already exists")
                prior += D(previous["usd"])
            out.mkdir(exist_ok=False)
            for key in ("pump.py", "CatalogBridge.java", "requirements.txt", "compare.py", "offline_checks.py"):
                (out / key).write_bytes((HERE / key).read_bytes())
            (out / "manifest.json").write_text(json.dumps({"baseline_usd": str(spent), "prior_langchain_usd": str(prior), "cap_usd": str(opts.approved_usd),
                "schedule": list(schedule()), "source_hashes": {p.name: digest(p) for p in out.iterdir()}}, indent=2) + "\n")
            journal = Journal(out / "live.ndjson", spent + prior, opts.approved_usd)
            for model, trial in schedule():
                result = execute(catalog, policy, model, trial, journal,
                                 httpx.HTTPTransport(retries=0, trust_env=False), keys[model])
                print(model, trial["id"], score(catalog.definitions["task"], result["answer"], result["calls"]),
                      "shared estimated USD", journal.spent, flush=True)

if __name__ == "__main__":
    main()
