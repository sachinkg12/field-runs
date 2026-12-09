#!/usr/bin/env python3
"""Exercise clean and deliberately flawed drafts through the actual live reviewer agents."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("live_config", ROOT / "scripts/live-config.py")
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

def main():
    env = config.environment(os.environ.get("STUDIO_LIVE_ENV_FILE"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory = ROOT / ".studio/reviewer-tests" / stamp
    directory.mkdir(parents=True)
    output = directory / "reviewers.json"
    jar = ROOT / "studio-server/target/studio-server-0.1.0-SNAPSHOT.jar"
    report = {"status":"failed","recordedAt":datetime.now(timezone.utc).isoformat(),"artifacts":str(directory.relative_to(ROOT)),"configuredModel":env["STUDIO_MODEL"]}
    try:
        # Use the exact dependencies/engine packaged in the executable app, not a separate API implementation.
        with tempfile.TemporaryDirectory(prefix="speaking-review-libs-") as libraries:
            with ZipFile(jar) as archive:
                for member in archive.namelist():
                    if member.startswith("BOOT-INF/lib/") and member.endswith(".jar"):
                        (Path(libraries) / Path(member).name).write_bytes(archive.read(member))
            with (directory / "probe.log").open("w") as log:
                process = subprocess.run(["java","--class-path",libraries+"/*",str(ROOT / "scripts/probes/LiveReviewerProbe.java"),str(output)],env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=480)
            if output.exists():
                report.update(json.loads(output.read_text()))
            if process.returncode != 0:
                report["status"]="failed"
                print("Reviewer probe failed; inspect the private local probe log.")
    except Exception as error:
        report["failureType"]=type(error).__name__
    if report["status"] == "passed":
        report["featureIds"]=["cited-passage-support","typed-agents","chat-client-agent"]
    evidence_path = ROOT / "docs/verification.json"
    evidence = json.loads(evidence_path.read_text())
    evidence["liveReviewers"] = report
    evidence.setdefault("liveReviewerAttempts",[]).append(report)
    evidence_path.write_text(json.dumps(evidence,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return 0 if report["status"] == "passed" else 1

if __name__ == "__main__":
    sys.exit(main())
