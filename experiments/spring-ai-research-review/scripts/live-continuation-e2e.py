#!/usr/bin/env python3
"""Own two isolated live services and exercise a registered UI flow."""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("live_config", ROOT / "scripts/live-config.py")
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

def ready(url):
    for _ in range(120):
        try:
            with urlopen(url, timeout=2) as response:
                return json.load(response)
        except Exception:
            time.sleep(.5)
    raise RuntimeError("Isolated service did not become ready; inspect private logs")

def main():
    env = config.environment(os.environ.get("STUDIO_LIVE_ENV_FILE"))
    flow = os.environ.get("STUDIO_LIVE_FLOW","continuation")
    flows = {"continuation":("live-continuation.mjs","liveContinuation","liveContinuationAttempts"),"ideas":("live-ideas.mjs","liveIdeas","liveIdeaAttempts"),"mcp-full":("live-mcp-full.mjs","liveMcpFull","liveMcpFullAttempts")}
    browser_script, evidence_key, attempts_key = flows[flow]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory = ROOT / (".studio/live-"+flow+"-tests") / stamp
    directory.mkdir(parents=True)
    studio_port = int(os.environ.get("STUDIO_LIVE_TEST_PORT", "18090"))
    research_port = int(os.environ.get("STUDIO_LIVE_RESEARCH_PORT", "18091"))
    for port in (studio_port, research_port):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    base, research = f"http://127.0.0.1:{studio_port}", f"http://127.0.0.1:{research_port}"
    env.update({"STUDIO_PORT":str(studio_port),"RESEARCH_PORT":str(research_port),
        "STUDIO_RESEARCH_URL":research,"RESEARCH_PUBLIC_URL":research,
        "STUDIO_DATA_DIRECTORY":str(directory / "state"),"STUDIO_REVISION_POLICY":"all-feedback",
        "STUDIO_LIVE_TEST_URL":base,"STUDIO_LIVE_ARTIFACT_DIRECTORY":str(directory)})
    report = {"status":"failed","recordedAt":datetime.now(timezone.utc).isoformat(),
        "configuredModel":env["STUDIO_MODEL"],"revisionPolicy":"all-feedback","scenario":"remote-research",
        "artifacts":str(directory.relative_to(ROOT)),"checks":{},
        "note":"Isolated live UI functional checks, not a factual-accuracy benchmark. Existing proposals are untouched. Workflow call counts exclude discovery and the remote researcher."}
    processes, logs = [], []
    started = time.monotonic()
    print("Live "+flow+" artifacts:",directory,flush=True)
    try:
        for module in ("research-server","studio-server"):
            log = (directory / (module+".log")).open("w")
            logs.append(log)
            processes.append(subprocess.Popen(["java","-jar",str(ROOT / module / "target" / (module+"-0.1.0-SNAPSHOT.jar"))],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT))
        ready(research+"/.well-known/agent-card.json")
        application = ready(base+"/api/config")
        assert application["mode"] == "live" and application["model"] == env["STUDIO_MODEL"]
        browser = subprocess.run(["node","e2e/"+browser_script],cwd=ROOT / "ui",env=env,timeout=1500)
        report.update(json.loads((directory / "browser.json").read_text()))
        assert browser.returncode == 0 and report["status"] == "passed"
    except Exception as error:
        report["status"] = "failed"
        report["failureType"] = type(error).__name__
        print("Live "+flow+" check failed; inspect private artifacts.",flush=True)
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
        report["seconds"] = round(time.monotonic()-started,3)
        evidence_path = ROOT / "docs/verification.json"
        evidence = json.loads(evidence_path.read_text())
        evidence[evidence_key] = report
        evidence.setdefault(attempts_key,[]).append(report)
        evidence_path.write_text(json.dumps(evidence,indent=2)+"\n")
        subprocess.run([sys.executable,str(ROOT / "scripts/update-coverage.py")],cwd=ROOT,check=True)
    print("Live "+flow+":",report["status"],flush=True)
    return 0 if report["status"] == "passed" else 1

if __name__ == "__main__":
    sys.exit(main())
