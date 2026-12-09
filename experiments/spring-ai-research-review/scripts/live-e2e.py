#!/usr/bin/env python3
"""Check real-model A2A workflows with owned or explicitly selected live services."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("live_config", ROOT / "scripts/live-config.py")
config_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config_module)
STAMP = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
PORT = int(os.environ.get("STUDIO_LIVE_TEST_PORT", "18090"))
RESEARCH_PORT = int(os.environ.get("STUDIO_LIVE_RESEARCH_PORT", "18091"))
BASE = f"http://127.0.0.1:{PORT}"
RESEARCH_BASE = f"http://127.0.0.1:{RESEARCH_PORT}"
BROWSER_APPROVAL = "--browser-approval" in sys.argv
EXISTING_SERVICES = "--existing-services" in sys.argv

def call(path, value=None, text=False):
    request = Request(BASE + "/api" + path,
        data=None if value is None else json.dumps(value).encode(),
        headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        body = response.read().decode()
        return body if text else json.loads(body)

def wait_for_server(url):
    for _ in range(120):
        try:
            with urlopen(url, timeout=2) as response:
                return json.load(response)
        except Exception:
            time.sleep(.5)
    raise RuntimeError("Isolated service did not become ready; inspect local test logs")

def wait_for_run(run_id):
    deadline = time.monotonic() + 600
    previous = None
    while time.monotonic() < deadline:
        run = call("/runs/" + run_id)
        progress = (run["status"], len(run["drafts"]), len(run["reviews"]), run["modelCalls"])
        if progress != previous:
            print(f"{progress[0]}: {progress[1]} drafts, {progress[2]} review rounds, {progress[3]} local model calls", flush=True)
            previous = progress
        if run["status"] != "RUNNING":
            return run
        time.sleep(1)
    raise TimeoutError("Live workflow exceeded the 10-minute test limit")

def record(report):
    path = ROOT / "docs/verification.json"
    evidence = json.loads(path.read_text()) if path.exists() else {}
    evidence["live"] = report
    evidence.setdefault("liveAttempts", []).append(report)
    path.write_text(json.dumps(evidence, indent=2) + "\n")
    subprocess.run([sys.executable, str(ROOT / "scripts/update-coverage.py")], cwd=ROOT, check=True)

def main():
    report = {"status": "not_run", "mode": "live", "recordedAt": datetime.now(timezone.utc).isoformat(),
        "checks": {}, "note": "A single supplied packet is a functional check, not an evaluation of factual accuracy or a performance benchmark. Local call/token observations exclude remote research usage."}
    try:
        env = config_module.environment()
    except ValueError:
        report["reason"] = "missing_credentials"
        record(report)
        print("Live test not run: configure OPENAI_API_KEY in the project's ignored .env or process environment. No provider request was made.")
        return 2
    for module in ("studio-server", "research-server"):
        if not (ROOT / module / "target" / f"{module}-0.1.0-SNAPSHOT.jar").is_file():
            report["reason"] = "missing_build"
            record(report)
            print("Run ./scripts/build.sh first.")
            return 2
    if not EXISTING_SERVICES:
        # Owned services require free ports. Existing-service mode must be explicitly requested.
        import socket
        sockets = []
        try:
            for port in (PORT, RESEARCH_PORT):
                sock = socket.socket()
                sockets.append(sock)
                sock.bind(("127.0.0.1", port))
        except OSError:
            report["reason"] = "test_port_in_use"
            record(report)
            print("A test port is already in use. Choose STUDIO_LIVE_TEST_PORT and STUDIO_LIVE_RESEARCH_PORT.")
            return 2
        finally:
            for sock in sockets:
                sock.close()
    directory = ROOT / ".studio/live-tests" / STAMP
    directory.mkdir(parents=True)
    report.update({"status": "failed", "configuredModel": env["STUDIO_MODEL"], "scenario": "remote-research",
        "artifacts": str(directory.relative_to(ROOT)), "featureIds": [], "existingServices": EXISTING_SERVICES})
    env.update({"STUDIO_PORT": str(PORT), "RESEARCH_PORT": str(RESEARCH_PORT),
        "STUDIO_RESEARCH_URL": RESEARCH_BASE, "RESEARCH_PUBLIC_URL": RESEARCH_BASE,
        "STUDIO_DATA_DIRECTORY": str(directory / "state")})
    env.setdefault("STUDIO_REVISION_POLICY", "all-feedback")
    processes, logs = [], []
    run_id = None
    started = time.monotonic()
    try:
        for module in (() if EXISTING_SERVICES else ("research-server", "studio-server")):
            log = (directory / f"{module}.log").open("w")
            logs.append(log)
            processes.append(subprocess.Popen(["java", "-jar", str(ROOT / module / "target" / f"{module}-0.1.0-SNAPSHOT.jar")],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT))
        wait_for_server(RESEARCH_BASE + "/.well-known/agent-card.json")
        config = wait_for_server(BASE + "/api/config")
        assert config["mode"] == "live", "Server did not enter live mode"
        assert config["model"] == env["STUDIO_MODEL"], "Configured model did not reach the application"
        report["revisionPolicy"] = config["revisionPolicy"]
        run = call("/runs", {"brief": config["sampleBrief"], "scenarioId": "remote-research"})
        run_id = run["id"]
        report["runId"] = run_id
        ready = wait_for_run(run_id)
        (directory / "before-approval.json").write_text(json.dumps(ready, indent=2) + "\n")
        checks = report["checks"]
        checks["a2a-research"] = any(event["type"].startswith("A2A") for event in ready["events"]) and bool(ready["drafts"])
        checks["parallel-review"] = bool(ready["reviews"]) and all(len(bundle["reviews"]) >= 2 for bundle in ready["reviews"])
        checks["revision"] = len({draft["research"]["request"]["revision"] for draft in ready["drafts"]}) >= 2
        assert ready["status"] == "AWAITING_APPROVAL", "Workflow did not reach approval; inspect saved result"
        candidate = ready["pendingApproval"]
        checks["source-validation"] = candidate["proposal"]["research"]["request"]["brief"] == config["sampleBrief"]
        sources = {source["id"]: source["text"] for source in config["sampleBrief"]["sources"]}
        findings = candidate["proposal"]["research"]["findings"]
        checks["source-validation"] &= bool(findings) and all(f["sourceId"] in sources and bool(f["passage"]) and f["passage"] in sources[f["sourceId"]] for f in findings)
        assert checks["source-validation"], "Original-source validation failed"
        assert not any(issue["severity"] == "blocking" for issue in candidate["issues"]), "Blocking review issue remains"
        if BROWSER_APPROVAL:
            print("READY_FOR_BROWSER_APPROVAL " + run_id, flush=True)
            deadline = time.monotonic() + 600
            browser_report = directory / "browser.json"
            while not browser_report.exists() and time.monotonic() < deadline:
                time.sleep(1)
            browser = json.loads(browser_report.read_text()) if browser_report.exists() else {}
            checks["browser-approval"] = browser.get("status") == "passed"
            assert checks["browser-approval"], "Browser approval check did not complete"
            report["browser"] = browser
        else:
            call("/runs/" + run_id + "/approval", {"approved": True, "comment": "Authorized automated functional test approval: original-source integrity checks passed and model reviews contain no blockers. This does not establish factual accuracy.",
                "expectedRevision": candidate["proposal"]["research"]["request"]["revision"]})
        approved = wait_for_run(run_id)
        (directory / "approved.json").write_text(json.dumps(approved, indent=2) + "\n")
        checks["approval"] = approved["status"] == "APPROVED"
        assert checks["approval"], "Approval did not complete"
        exported = call("/runs/" + run_id + "/export", text=True)
        (directory / "proposal.md").write_text(exported)
        checks["export"] = exported.startswith("# ")
        report.update({"drafts": len(approved["drafts"]), "reviewRounds": len(approved["reviews"]),
            "localModelCalls": approved["modelCalls"], "localInputTokens": approved["inputTokens"],
            "localOutputTokens": approved["outputTokens"],
            "remainingBlockingIssues": sum(issue["severity"] == "blocking" for issue in approved["result"]["issues"]),
            "remainingAdvisoryIssues": sum(issue["severity"] == "advisory" for issue in approved["result"]["issues"]),
            "eventCounts": dict(Counter(event["type"] for event in approved["events"]))})
        checks["live-model"] = approved["modelCalls"] > 0
        checks["reported-usage"] = (approved["inputTokens"] or 0) > 0 and (approved["outputTokens"] or 0) > 0
        report["featureIds"] = [feature for feature, check in {
            "live-model": "live-model", "a2a-typed": "a2a-research", "source-validation": "source-validation",
            "human-approval": "approval", "usage": "reported-usage", "conditional-edges": "revision"
        }.items() if checks.get(check)]
        report["status"] = "passed" if all(checks.values()) else "partial"
        if not checks["revision"]:
            report["revisionNote"] = "No second draft was produced. Revision remains unverified with a live model; a clean first pass does not exercise the revision edge."
    except Exception as error:
        # Do not copy provider response bodies, request headers or credentials into documentation.
        report["failureType"] = type(error).__name__
        print("Live check did not complete. Inspect the private local artifacts for details.", flush=True)
        if run_id:
            try:
                (directory / "last-run.json").write_text(json.dumps(call("/runs/" + run_id), indent=2) + "\n")
            except Exception:
                pass
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()
        report["seconds"] = round(time.monotonic() - started, 3)
        record(report)
    print("Live verification:", report["status"], flush=True)
    return 0 if report["status"] == "passed" else 1

if __name__ == "__main__":
    sys.exit(main())
