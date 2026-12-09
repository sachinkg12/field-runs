#!/usr/bin/env python3
"""Verify the actual local HTTP applications. Only deterministic demo mode is allowed."""
import json, os, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
ROOT=Path(__file__).resolve().parents[1]
BASE=os.environ.get("STUDIO_TEST_URL","http://127.0.0.1:8090")
def call(path, value=None):
    request=Request(BASE+"/api"+path, data=None if value is None else json.dumps(value).encode(), headers={"Content-Type":"application/json"})
    with urlopen(request,timeout=10) as response: return json.load(response)
def wait(id, status):
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        run=call("/runs/"+id)
        if run["status"]==status: return run
        if run["status"]=="FAILED": raise AssertionError(run["error"])
        time.sleep(.1)
    raise AssertionError(f"{id} did not reach {status}: {run['status']}")
config=call("/config")
assert config["mode"]=="demo", "Smoke checks require demo mode; no live model calls are made."
results=[]
for scenario in config["scenarios"]:
    started=time.monotonic()
    run=call("/runs",{"brief":config["sampleBrief"],"scenarioId":scenario["id"]})
    ready=wait(run["id"],"AWAITING_APPROVAL")
    assert ready["pendingApproval"]["issues"]==[]
    assert ready["pendingApproval"]["proposal"]["research"]["request"]["brief"]==config["sampleBrief"]
    if scenario["id"]=="review-loop": assert len(ready["drafts"])==2
    call("/runs/"+run["id"]+"/approval",{"approved":True,"comment":"HTTP integration check", "expectedRevision":ready["pendingApproval"]["proposal"]["research"]["request"]["revision"]})
    approved=wait(run["id"],"APPROVED")
    assert approved["inputTokens"] is None and approved["outputTokens"] is None
    if scenario["id"]=="remote-research": assert any(e["type"].startswith("A2A") for e in approved["events"])
    results.append({"scenario":scenario["id"],"status":"passed","seconds":round(time.monotonic()-started,3),"modelCalls":approved["modelCalls"]})
    print(scenario["id"],"passed",flush=True)
run=call("/runs",{"brief":config["sampleBrief"],"scenarioId":"standard"})
call("/runs/"+run["id"]+"/cancel",{})
assert call("/runs/"+run["id"])["status"]=="CANCELLED"
results.append({"scenario":"http-cancellation","status":"passed"})
out=ROOT/"docs/verification.json"
data=json.loads(out.read_text()) if out.exists() else {}
data["http"]={"mode":"demo","baseUrl":BASE,"scenarios":results,"note":"Elapsed times are local fixture execution, not live model latency or a benchmark. modelCalls counts locally observed calls and excludes calls inside the remote service."}
out.write_text(json.dumps(data,indent=2)+"\n")
