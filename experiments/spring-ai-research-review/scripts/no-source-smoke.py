#!/usr/bin/env python3
"""Verify the real no-document discovery path without approving an idea or starting a proposal."""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("live_config",ROOT/"scripts/live-config.py")
config=importlib.util.module_from_spec(spec);spec.loader.exec_module(config)

def main():
    env=config.environment(os.environ.get("STUDIO_LIVE_ENV_FILE"))
    directory=ROOT/".studio/no-source-tests"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory.mkdir(parents=True)
    port=int(os.environ.get("STUDIO_NO_SOURCE_TEST_PORT","38090"));base=f"http://127.0.0.1:{port}/api"
    with socket.socket() as sock:sock.bind(("127.0.0.1",port))
    env.update({"STUDIO_PORT":str(port),"STUDIO_DATA_DIRECTORY":str(directory/"state")})
    report={"status":"failed","recordedAt":datetime.now(timezone.utc).isoformat(),"model":env["STUDIO_MODEL"],"artifacts":str(directory.relative_to(ROOT)),"checks":{}}
    def call(path,payload=None):
        request=Request(base+path,data=None if payload is None else json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
        with urlopen(request,timeout=180) as response:return json.load(response)
    with (directory/"studio.log").open("w") as log:
        process=subprocess.Popen(["java","-jar",str(ROOT/"studio-server/target/studio-server-0.1.0-SNAPSHOT.jar")],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                try:call("/config");break
                except Exception:time.sleep(.25)
            before=call("/runs")
            request={"direction":"Find practical talk ideas about MCP with Spring AI.","audience":"Java and Spring developers","sources":[]}
            print("Testing public discovery with sources=[]; proposal execution remains unapproved",flush=True)
            ideas=call("/ideas",request)
            (directory/"ideas.json").write_text(json.dumps(ideas,indent=2)+"\n")
            checks=report["checks"]
            checks["empty-input-sources-use-web"]=ideas["sourceMode"]=="web"
            checks["ideas-returned"]=bool(ideas["ideas"])
            checks["fetched-sources-valid"]=bool(ideas["sources"]) and all(s["title"].strip() and len(s["title"].encode("utf-16-le"))//2<=300 and s["text"].strip() for s in ideas["sources"])
            after=call("/runs")
            checks["waits-for-idea-approval"]=ideas["runId"]=="" and after==before
            report.update({"status":"passed" if all(checks.values()) else "failed","ideaCount":len(ideas["ideas"]),"sourceCount":len(ideas["sources"]),"sourceTitleLengths":[len(s["title"].encode("utf-16-le"))//2 for s in ideas["sources"]],"newProposalRuns":len(after)-len(before),"ideaSetId":ideas["id"]})
        except Exception as error:report["failureType"]=type(error).__name__
        finally:
            process.terminate()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    path=ROOT/"docs/verification.json";evidence=json.loads(path.read_text());evidence["noSourceDiscoveryFix"]=report;evidence.setdefault("noSourceDiscoveryAttempts",[]).append(report);path.write_text(json.dumps(evidence,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return 0 if report["status"]=="passed" else 1

if __name__=="__main__":sys.exit(main())
