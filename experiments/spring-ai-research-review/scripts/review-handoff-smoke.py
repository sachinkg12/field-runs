#!/usr/bin/env python3
"""Repeat a saved failed run's input and verify a bounded handoff without approving it."""
import json,os,sys,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen

ROOT=Path(__file__).resolve().parents[1]
BASE=os.environ.get("STUDIO_TEST_URL","http://127.0.0.1:8090")
def call(path,value=None):
    request=Request(BASE+"/api"+path,data=None if value is None else json.dumps(value).encode(),headers={"Content-Type":"application/json"})
    with urlopen(request,timeout=10) as response:return json.load(response)

if len(sys.argv)!=2:sys.exit("Usage: python3 scripts/review-handoff-smoke.py ORIGINAL_RUN_ID")
original=call('/runs/'+sys.argv[1])
created=call('/runs',{'brief':original['request']['brief'],'scenarioId':original['scenarioId']})
directory=ROOT/'.studio/handoff-checks'/created['id'];directory.mkdir(parents=True)
report={'status':'failed','mode':created['mode'],'reproducesRunId':original['id'],'runId':created['id'],
    'artifacts':str(directory.relative_to(ROOT)),'recordedAt':datetime.now(timezone.utc).isoformat()}
previous=None
try:
    deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        run=call('/runs/'+created['id'])
        progress=(run['status'],len(run['drafts']),len(run['reviews']))
        if progress!=previous:print(json.dumps({'status':progress[0],'drafts':progress[1],'reviewRounds':progress[2]}),flush=True);previous=progress
        if run['status']!='RUNNING':break
        time.sleep(1)
    (directory/'run.json').write_text(json.dumps(run,indent=2)+'\n')
    roots=[event['message'] for event in run['events'] if event['type']=='NodeStartedEvent' and event['path']=='']
    checks={'originalBriefPreserved':run['request']['brief']==original['request']['brief'],
        'sameScenario':run['scenarioId']==original['scenarioId'],
        'boundedResearchRounds':1<=roots.count('Started research')<=3,
        'researchDraftReviewChecksExecuted':all(node in roots for node in ('Started research','Started draft','Started reviews','Started checks','Started validate','Started approval')),
        'humanReviewWaiting':run['status']=='AWAITING_APPROVAL' and run['pendingApproval'] is not None}
    assert all(checks.values()),'The run did not reach the expected bounded human-review handoff'
    candidate=run['pendingApproval'];blocking=sum(issue['severity']=='blocking' for issue in candidate['issues'])
    report.update({'status':'passed','checks':checks,'drafts':len(run['drafts']),'reviewRounds':len(run['reviews']),
        'blockingIssues':blocking,'advisoryIssues':sum(issue['severity']=='advisory' for issue in candidate['issues']),
        'approvalAllowed':blocking==0,'note':'The run is intentionally left waiting for the user. Blocking findings disable approval; they do not skip human review.'})
    print('READY_FOR_HUMAN_REVIEW '+run['id'],flush=True)
except Exception as error:
    report['failureType']=type(error).__name__
finally:
    path=ROOT/'docs/verification.json';evidence=json.loads(path.read_text());evidence['humanReviewHandoff']=report
    path.write_text(json.dumps(evidence,indent=2)+'\n')
    (directory/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
if report['status']!='passed':sys.exit(1)
