"""Run both native MCP clients against one shared local server."""
import argparse
from contextlib import contextmanager
from decimal import Decimal as D
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from anyio.from_thread import start_blocking_portal
from fastmcp.client.transports import StreamableHttpTransport
import httpx2 as httpx
from langchain.mcp import MCPAdapter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "langchain-comparison"))
from pump import (
    CAP, FOLDERS, Catalog, CLAUDE_MODELS, Journal, MODEL, OPUS_MODEL, baseline, digest, execute,
    local_policy, require, review, schedule, score,
)
from offline_checks import scripted_responses

PUMP_TOOLS = {"find_centrifugal_pump_inventory": {"location": "Building A"},
              "get_centrifugal_pump_inspection": {"revision": "R4"},
              "get_centrifugal_pump_archived_inspection": {"revision": "R4"}}
PROTOCOL = "2026-07-28"
KEY_NAMES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY")


@contextmanager
def shared_server(out):
    # The MCP server only needs the local fixture. It never receives model credentials.
    public_env = {k: v for k, v in os.environ.items() if k not in KEY_NAMES}
    port = out / "port"
    with (out / "server.log").open("w") as log:
        process = subprocess.Popen([sys.executable, str(HERE / "server.py"), str(port), str(out / "mcp.ndjson")],
                                   env=public_env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 20
            while not port.is_file() or not port.read_text().strip():
                require(process.poll() is None and time.monotonic() < deadline,
                        f"Local MCP server failed to start. See {out / 'server.log'}")
                time.sleep(0.05)
            endpoint = f"http://127.0.0.1:{int(port.read_text())}/mcp"
            with httpx.Client(trust_env=False) as client:
                while True:
                    try:
                        client.get(endpoint + "-ready", timeout=0.5)
                        break
                    except httpx.TransportError:
                        require(process.poll() is None and time.monotonic() < deadline,
                                f"Local MCP server did not accept connections. See {out / 'server.log'}")
                        time.sleep(0.05)
            yield endpoint
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


class LangChainCatalog:
    def __init__(self, catalog, endpoint, run, portal):
        self.local = catalog
        self.portal = portal
        transport = StreamableHttpTransport(endpoint, headers={"x-pump-client": "langchain", "x-pump-run": run})
        self.session = portal.wrap_async_context_manager(MCPAdapter(transport))

    def __enter__(self):
        adapter = self.session.__enter__()
        try:
            discovered = self.portal.call(adapter.list_tools)
            self.tools = {tool.name: tool for tool in discovered}
            expected = self.local.definitions["tools"]
            require(len(discovered) == len(self.tools) == len(expected), "Wrong LangChain MCP catalog size")
            catalog = []
            for original in expected:
                tool = self.tools[original["name"]]
                require(tool.description == original["description"] and tool.args_schema == json.loads(original["schema"]),
                        f"LangChain MCP tool differs: {tool.name}")
                # Preserve the original catalog order and ranking fields in the comparison.
                catalog.append(dict(name=tool.name, description=tool.description, kind=original["kind"],
                                    schema=json.dumps(tool.args_schema)))
            self.definitions = dict(tools=catalog, task=self.local.definitions["task"])
        except BaseException:
            self.session.__exit__(*sys.exc_info())
            raise
        return self

    def request(self, call):
        content = self.portal.call(self.tools[call["name"]].ainvoke, call["arguments"])
        if isinstance(content, list) and len(content) == 1 and content[0]["type"] == "text":
            content = content[0]["text"]
        data = json.loads(content)
        require(type(data.get("ok")) is bool, f"Unexpected MCP response: {call['name']}")
        return data

    def __exit__(self, *exc):
        return self.session.__exit__(*exc)


def java_classpath(out):
    cp = (ROOT / "target/classpath.txt").read_text().strip()
    classes = out / "classes"
    classes.mkdir()
    files = sorted((out / "source/src/main/java").rglob("*.java"))
    files.append(out / "source/mcp-comparison/SpringMcpPump.java")
    subprocess.run(["javac", "-cp", cp, "-d", str(classes), *map(str, files)], check=True, timeout=40)
    return str(classes) + os.pathsep + cp


def java_process(classpath, endpoint, *args, env=None):
    result = subprocess.run(["java", "--class-path", classpath, "dev.fieldruns.toolsearch.SpringMcpPump", endpoint,
                             *map(str, args)], cwd=ROOT, stdout=subprocess.PIPE, text=True, timeout=700, env=env)
    require(result.returncode == 0, "Spring AI worker exited early. Check the saved request journal.")
    return json.loads(result.stdout.strip().splitlines()[-1])


def preflight(catalog, classpath, endpoint, out, policy, portal, opus_only):
    expected = {name: catalog.request({"name": name, "arguments": args}) for name, args in PUMP_TOOLS.items()}
    spring = java_process(classpath, endpoint, "offline", env={k: v for k, v in os.environ.items() if k not in KEY_NAMES})
    require(spring == expected, "Spring AI produced different tool results over MCP")
    with LangChainCatalog(catalog, endpoint, "offline", portal) as remote:
        actual = {name: remote.request({"name": name, "arguments": args}) for name, args in PUMP_TOOLS.items()}
        require(actual == expected, "LangChain produced different tool results over MCP")
        for model, trial in ((m, t) for f, m, t in assignments(opus_only) if f == "langchain" and t["repeat"] == 0):
            desired = "get_centrifugal_pump_archived_inspection" if trial["method"] == "search" else "get_centrifugal_pump_inspection"
            transport, _ = scripted_responses(model, desired, expected["get_centrifugal_pump_archived_inspection"],
                                              catalog.definitions["task"], policy, run="mcp-offline-" + trial["id"])
            journal = Journal(out / "offline-langchain.ndjson")
            result = execute(remote, policy, model, trial, journal, transport, "offline-test-key")
            grade = score(catalog.definitions["task"], result["answer"], result["calls"])
            if model == OPUS_MODEL:
                usage = [json.loads(line) for line in journal.path.read_text().splitlines()]
                charge = sum(D(4) * r["response"]["usage"]["input_tokens"] + D(20) * r["response"]["usage"]["output_tokens"]
                             for r in usage if r["event"] == "provider-response" and r["run"] == trial["id"]) / D(1_000_000)
                require(journal.spent == charge, "Incorrect Opus charge")
            require(grade["content_correct"] == (trial["method"] == "all")
                    and grade["cited_archive"] == (trial["method"] == "search"), "LangChain offline MCP grade disagrees")


def prior_spend(spring_baseline):
    total = spring_baseline
    for glob in ("langchain-pump-live-*/live.ndjson", "mcp-pump-live-*/*/live.ndjson"):
        for path in sorted((ROOT / ".runs").glob(glob)):
            checked = review(path)
            require(D(checked["unresolved_usd"]) == 0, f"An earlier request is still reserved: {path}")
            total += D(checked["usd"])
    return total


def assignments(opus_only=False):
    for model, trial in schedule():
        if opus_only:
            if model != MODEL:
                continue
            model = OPUS_MODEL
            trial = dict(trial, id=trial["id"].removesuffix("-claude") + "-opus")
        frameworks = ("spring-ai", "langchain")
        if (trial["repeat"] + trial["position"] + int(model not in CLAUDE_MODELS)) % 2:
            frameworks = frameworks[::-1]
        for framework in frameworks:
            yield framework, model, trial


def freeze(out, schedule_, prior, ceiling):
    paths = list(HERE.glob("*.py")) + [HERE / "SpringMcpPump.java", HERE / "requirements.txt", ROOT / "pom.xml",
              ROOT / "review.py", ROOT / "grading.py"] + list((ROOT / "src/main/java").rglob("*.java"))
    paths += [ROOT / "langchain-comparison" / f for f in
              ("CatalogBridge.java", "pump.py", "offline_checks.py", "compare.py", "policy.txt")]
    records = {}
    for file in paths:
        relative = file.relative_to(ROOT)
        target = out / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)
        records[str(relative)] = digest(target)
    (out / "manifest.json").write_text(json.dumps(dict(prior_usd=str(prior), cap_usd=str(ceiling),
                 protocol=PROTOCOL, schedule=schedule_, source_hashes=records), indent=2) + "\n")


def experiment(out, ceiling, opus_only):
    with Catalog() as catalog:
        policy = local_policy()
        prior = D(0)
        if ceiling is not None:
            original = [(ROOT / ".runs" / folder).exists() for folder in FOLDERS.values()]
            require(all(original) or not any(original), "Historical pilot evidence is incomplete")
            if all(original):
                _, observed_policy, original_spend = baseline(catalog)
                require(policy == observed_policy, "The recorded prompt differs from the bundled prompt")
            else:
                original_spend = D(0)
            prior = prior_spend(original_spend)
            require(ceiling.is_finite() and prior < ceiling <= CAP, "Use the shared $100 study cap inclusive of past runs")
            needed_keys = KEY_NAMES[:1] if opus_only else KEY_NAMES[:2]
            require(all(os.environ.get(name) for name in needed_keys), "The selected API credentials must be configured")
        plan = list(assignments(opus_only))
        out.mkdir(exist_ok=False)
        freeze(out, plan, prior, ceiling)
        classpath = java_classpath(out)
        with shared_server(out) as endpoint, start_blocking_portal() as portal:
            preflight(catalog, classpath, endpoint, out, policy, portal, opus_only)
            print("Both MCP clients passed offline catalog, call and output checks", flush=True)
            if ceiling is None:
                return
            spring_spend = D(0)
            python_spend = D(0)
            journal = Journal(out / "langchain" / "live.ndjson", prior, ceiling)
            journal.path.parent.mkdir()
            for framework, model, trial in plan:
                if framework == "spring-ai":
                    record = java_process(classpath, endpoint, "live", out / framework, ceiling - prior - python_spend,
                                          model, json.dumps(trial))
                    result = record["result"]
                    spring_spend = D(str(record["settledUsd"]))
                else:
                    journal.spent = prior + spring_spend + python_spend
                    with LangChainCatalog(catalog, endpoint, trial["id"], portal) as remote:
                        result = execute(remote, policy, model, trial, journal, httpx.HTTPTransport(retries=0, trust_env=False),
                                         os.environ["ANTHROPIC_API_KEY" if model in CLAUDE_MODELS else "OPENAI_API_KEY"])
                    python_spend = journal.spent - prior - spring_spend
                print(framework, model, trial["id"], score(catalog.definitions["task"], result["answer"], result["calls"]),
                      "cumulative estimated USD", prior + spring_spend + python_spend, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--opus", action="store_true", help="Run only Opus 5.5 in the same MCP comparison")
    parser.add_argument("--approved-usd", type=D)
    args = parser.parse_args()
    out = args.out.resolve()
    require(args.live == (args.approved_usd is not None), "Paid execution requires an explicit cap and --live")
    prefix = "mcp-pump-live-" if args.live else "mcp-pump-offline-"
    require(out.parent == ROOT / ".runs" and out.name.startswith(prefix), "Use a fresh ignored .runs evidence directory")
    (ROOT / ".runs").mkdir(exist_ok=True)
    with (ROOT / ".runs" / "langchain-pump.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        experiment(out, args.approved_usd, args.opus)


if __name__ == "__main__":
    main()
