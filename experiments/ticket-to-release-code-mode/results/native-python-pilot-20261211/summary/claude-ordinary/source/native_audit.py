"""Reconstruct native requests, billing and application outcomes from saved packets."""
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from credential_smoke import CATALOG,AUTHORIZATION
from clients.contracts import Definition
from native_models import CODECS
from native_budget import usage_for,charge,MAX_INPUT,validate_baseline
from live_audit import Evidence,TraceValidator,lines
from summary_audit import SummaryTraceValidator


def sha(value):return hashlib.sha256(value).hexdigest()


def comparable(value):
    """Dictionary key order inside a JSON tool result has no semantic meaning."""
    value=json.loads(json.dumps(value))
    def visit(v):
        if isinstance(v,dict):
            if v.get('type')=='tool_result':v['content']=json.loads(v['content'])
            elif v.get('type')=='function_call_output':v['output']=json.loads(v['output'])
            elif v.get('type')=='function_result':
                for c in v['result']:
                    if c['type']=='text':c['text']=json.loads(c['text'])
            for child in v.values():visit(child)
        elif isinstance(v,list):
            for child in v:visit(child)
    visit(value);return value


def validate_task(config,journal):
    tasks=[t for t in journal['native_tasks'] if t['id']==config['task_id']]
    assert len(tasks)==1
    task=tasks[0]
    assert task.get('evidence_kind','fixture-provider')==config['kind'],'Prepared evidence cannot be relabeled as provider measurements'
    assert task['model']==CATALOG[config['provider']].model and task['kind']=='workflow'
    expected=f"workflow:{task['model']}:{config['workload']}:{config['mode']}"
    assert task['id']==expected
    source_hash=sha(json.dumps(config['source_sha256'],sort_keys=True).encode())
    assert task['source_sha256']==source_hash,'Task source differs from frozen configuration'
    assert task['status'] in {'finished','failed'}


def audit(folder):
    folder=Path(folder);config=json.loads((folder/'configuration.json').read_text())
    for path,h in config['source_sha256'].items():assert sha((folder/'source'/path).read_bytes())==h
    p=CATALOG[config['provider']];codec=CODECS[config['provider']]()
    journal=json.loads((folder/'budget-journal.json').read_text());assert journal['authorization']==AUTHORIZATION
    if config['kind']=='actual-provider':validate_baseline(journal)
    validate_task(config,journal)
    rows={r['id']:r for r in journal['requests']};assert len(rows)==len(journal['requests'])
    settled=sum((Decimal(r['settled_usd']) for r in rows.values() if r['settled_usd'] is not None),Decimal(0))
    held=sum((Decimal(r['reserved_usd']) for r in rows.values() if r['settled_usd'] is None),Decimal(0))
    assert settled+held<=Decimal('5')
    events=lines(folder/'client-events.jsonl');responses=[e['content'] for e in events if e['event']=='model-response']
    dispatches=[e['call'] for e in events if e['event']=='dispatch'];results=[e for e in events if e['event']=='tool-result']
    errors=[e for e in events if e['event']=='tool-error']
    proposed=[b for bs in responses for b in bs if b['type']=='tool_use'];ids={b['id']:b for b in proposed}
    assert len(ids)==len(proposed) and len({b['id'] for b in dispatches})==len(dispatches)
    assert all(b==ids.get(b['id']) for b in dispatches)
    assert len({r['tool_use_id'] for r in results+errors})==len(results+errors)
    assert {r['tool_use_id'] for r in results+errors}=={b['id'] for b in dispatches}
    execution=json.loads((folder/'execution.json').read_text())
    if execution['client_returncode']==0:assert len(dispatches)==len(proposed) and not errors
    by_id={r['tool_use_id']:r for r in results}
    tools=[Definition(t['name'],t['description'],t['input_schema']) for t in config['tool_definitions']]
    history=codec.user(config['task']);total=Decimal(0);usage={'input':0,'output':0,'cached':0};requests=0
    packets=sorted((folder/'native-requests').glob('[0-9][0-9][0-9]'))
    taskrows={k:v for k,v in rows.items() if v.get('task_id')==config['task_id']}
    seen=set();provider_ids=set()
    for i,packet in enumerate(packets):
        body_raw=(packet/'request.json').read_bytes();body=json.loads(body_raw);receipt=json.loads((packet/'receipt.json').read_text())
        row=taskrows[receipt['journal_id']];assert receipt['journal_id'] not in seen;seen.add(receipt['journal_id'])
        assert sha(body_raw)==receipt['request_sha256']==row['request_sha256']
        assert row['model']==p.model and row['max_input_tokens']==MAX_INPUT
        assert row['max_output_tokens']==config['output_limit'] and row['body_bytes']==len(body_raw)
        assert comparable(body)==comparable(codec.payload(p.model,config['system'],history,tools,config['output_limit'])),'Native history/catalog mismatch'
        requests+=1
        if receipt.get('estimated_usd') is None:
            assert execution['client_returncode']!=0 and i==len(packets)-1
            continue
        response_raw=(packet/'response.json').read_bytes();assert sha(response_raw)==receipt['response_sha256']
        response=json.loads(response_raw);assert response['model']==p.model
        if config['kind']=='actual-provider':
            assert receipt['transport_kind']=='actual-provider' and receipt['endpoint']==p.endpoint
            identity=response.get('id')
            assert isinstance(identity,str) and identity and identity not in provider_ids
            assert not any(s in identity.lower() for s in ['fixture','prepared'])
            assert not any(s in (receipt.get('provider_request_id') or '').lower() for s in ['fixture','prepared'])
            provider_ids.add(identity)
        u=usage_for(p,response);cost=charge(p,u,config['output_limit'])
        assert u==receipt['usage']==row['usage']
        assert cost==Decimal(receipt['estimated_usd'])==Decimal(row['settled_usd'])<=Decimal(row['reserved_usd'])
        total+=cost
        for key in usage:usage[key]+=u[key]
        try:blocks=codec.normalize(response)
        except ValueError:
            assert execution['client_returncode']!=0 and i==len(packets)-1;continue
        if not blocks:
            assert execution['client_returncode']!=0 and i==len(packets)-1
            continue
        assert i<len(responses) and blocks==responses[i]
        history.extend(codec.assistant(response))
        toolcalls=[b for b in blocks if b['type']=='tool_use']
        if toolcalls and all(b['id'] in by_id for b in toolcalls):
            blocks=[{'type':'tool_result','tool_use_id':b['id'],'content':json.dumps(by_id[b['id']]['result'])} for b in toolcalls]
            history.extend(codec.results(blocks,{b['id']:b['name'] for b in toolcalls}))
    assert seen==set(taskrows) and len(responses)<=requests
    runtime=json.loads((folder/'runtime-executions.json').read_text());parents=set()
    programs=Counter(sha(b['input']['code'].encode()) for b in dispatches if b['name']=='codemode' and set(b['input'])=={'code'})
    opened=Counter();opened_ids={};finished={}
    for r in runtime:
        assert r['task_fingerprint']==config['task_fingerprint']
        parents.add(r['execution_id'])
        if r['event']=='opened':
            assert r['execution_id'] not in opened_ids
            opened_ids[r['execution_id']]=r;opened[r['code_sha256']]+=1
        if r['event']=='result':
            assert r['execution_id'] not in finished;finished[r['execution_id']]=r['result']
    assert opened<=programs
    for r in results:
        assert r['name']==ids[r['tool_use_id']]['name']
        if r['name']=='codemode':
            v=r['result'];identity=v['execution_id']
            assert identity in opened_ids and v.get('execution_closed') is True
            assert opened_ids[identity]['code_sha256']==sha(ids[r['tool_use_id']]['input']['code'].encode())
            assert finished[identity]==v
    if config['ordinary_execution_id']:parents.add(config['ordinary_execution_id'])
    e=Evidence(folder,config,json.loads((folder/'state.json').read_text()),events,[],journal,{'parents':parents})
    {'coding':TraceValidator,'summary':SummaryTraceValidator}[config['workload']]().validate(e)
    e.facts.pop('parents')
    return {'kind':config['kind'],'provider':config['provider'],'model':p.model,'task_id':config['task_id'],
        'client':'python','workload':config['workload'],'mode':config['mode'],'audit_passed':True,
        'estimated_usd':str(total),'usage':usage,'model_requests':requests,'tool_calls':len(dispatches),
        'accounting_complete':not held,'pilot_spent_usd':str(settled),**execution,**e.facts}
