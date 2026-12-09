#!/usr/bin/env python3
"""Start an isolated app process, terminate it at approval, and verify durable resume."""
import json, os, subprocess, tempfile, time
from pathlib import Path
from urllib.request import Request, urlopen
ROOT=Path(__file__).resolve().parents[1]
PORT=int(os.environ.get("STUDIO_RESTART_TEST_PORT","18090"))
def call(path, data=None):
    req=Request(f"http://127.0.0.1:{PORT}/api"+path,data=None if data is None else json.dumps(data).encode(),headers={"Content-Type":"application/json"})
    with urlopen(req,timeout=5) as response:return json.load(response)
def wait_ready():
    for _ in range(100):
        try:return call("/config")
        except Exception:time.sleep(.1)
    raise AssertionError("Isolated server did not start")
def wait_status(id,status):
    for _ in range(200):
        run=call("/runs/"+id)
        if run["status"]==status:return run
        if run["status"]=="FAILED":raise AssertionError(run["error"])
        time.sleep(.1)
    raise AssertionError("Run did not reach "+status)
with tempfile.TemporaryDirectory(prefix="speaking-restart-") as directory:
    env={**os.environ,"STUDIO_PORT":str(PORT),"STUDIO_MODEL_MODE":"demo","STUDIO_DATA_DIRECTORY":directory}
    log=open(Path(directory)/"server.log","w")
    def launch():return subprocess.Popen(["java","-jar",str(ROOT/"studio-server/target/studio-server-0.1.0-SNAPSHOT.jar")],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    process=launch()
    try:
        config=wait_ready(); run=call("/runs",{"brief":config["sampleBrief"],"scenarioId":"review-loop"})
        before=wait_status(run["id"],"AWAITING_APPROVAL")
        process.terminate();process.wait(timeout=15)
        process=launch();wait_ready()
        restored=call("/runs/"+run["id"])
        assert restored["status"]=="AWAITING_APPROVAL"
        call("/runs/"+run["id"]+"/approval",{"approved":True,"comment":"Reviewed after application restart","expectedRevision":restored["pendingApproval"]["proposal"]["research"]["request"]["revision"]})
        after=wait_status(run["id"],"APPROVED")
        assert after["drafts"]==before["drafts"] and after["modelCalls"]==before["modelCalls"]
        assert after["reviews"]==before["reviews"]
        report={"status":"passed","mode":"demo","draftsBefore":len(before["drafts"]),"draftsAfter":len(after["drafts"]),"modelCallsBefore":before["modelCalls"],"modelCallsAfter":after["modelCalls"],"reviewRecordsEqual":after["reviews"]==before["reviews"],"note":"A separate JVM was terminated and rebuilt using persistent checkpoints and JDBC sessions. Approval resumed without regenerating the draft."}
        out=ROOT/"docs/verification.json";data=json.loads(out.read_text()) if out.exists() else {};data["processRestart"]=report;out.write_text(json.dumps(data,indent=2)+"\n")
        print(json.dumps(report,indent=2))
    finally:
        process.terminate();process.wait(timeout=15);log.close()
