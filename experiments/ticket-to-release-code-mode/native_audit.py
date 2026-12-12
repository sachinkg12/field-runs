"""Reconstruct native requests, billing and application outcomes from saved packets."""
from audit_runtime import require_assertions
require_assertions(__debug__)

from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from credential_smoke import CATALOG,AUTHORIZATION
from clients.contracts import Definition
from native_models import CODECS
from native_budget import usage_for,charge,MAX_INPUT,validate_baseline,REPLACEMENT_GRANTS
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


def required_id(response,receipt,body):
    identity=response.get('id')
    assert isinstance(identity,str) and identity
    return identity


def gemini_id(response,receipt,body):
    if response.get('id'):return required_id(response,receipt,body)
    # Observed native stateless responses omit both interaction ID and HTTP ID.
    # Keep that absence explicit; this hash is our receipt identity, not Google's.
    assert body.get('store') is False and response.get('object')=='interaction'
    assert isinstance(response.get('created'),str) and isinstance(response.get('updated'),str)
    for step in response['steps']:
        if step['type']=='thought':assert not str(step.get('signature','')).startswith('fixture')
    return 'local-response-sha256:'+receipt['response_sha256']


PROVENANCE={'claude':required_id,'openai':required_id,'gemini':gemini_id}


def validate_task(config,journal):
    tasks=[t for t in journal['native_tasks'] if t['id']==config['task_id']]
    assert len(tasks)==1
    task=tasks[0]
    assert task.get('evidence_kind','fixture-provider')==config['kind'],'Prepared evidence cannot be relabeled as provider measurements'
    assert task['model']==CATALOG[config['provider']].model and task['kind']=='workflow'
    expected=f"workflow:{task['model']}:{config['workload']}:{config['mode']}"
    if config.get('replacement_for'):
        assert config['replacement_for']==expected
        grant=REPLACEMENT_GRANTS[task['id']]
        assert grant['original']==expected and task['replaces']==expected
        assert task['replacement_instruction']==grant['instruction']
        originals=[t for t in journal['native_tasks'] if t['id']==expected]
        assert len(originals)==1 and originals[0]['status']=='failed' and task['evidence_kind']=='actual-provider'
        expected+=':replacement-1'
    assert task['id']==expected
    source_hash=sha(json.dumps(config['source_sha256'],sort_keys=True).encode())
    assert task['source_sha256']==source_hash,'Task source differs from frozen configuration'
    assert task['status'] in {'finished','failed'}


class LegacyAuditProtocol:
    name='native-python-v1'

    def validate_journal(self,config,journal,folder):
        assert journal['authorization']==AUTHORIZATION
        if config['kind']=='actual-provider':validate_baseline(journal)
        validate_task(config,journal)

    def ceiling(self,journal):return Decimal('5')

    def validate_request(self,body,expected,config,index):
        assert comparable(body)==comparable(expected),'Native history/catalog mismatch'

    def account(self,provider,response,limit):
        usage=usage_for(provider,response)
        return usage,charge(provider,usage,limit)

    def unpriced(self,packet,receipt,config,provider):pass

    def forwarded(self,packet,response,usage,config,index):return True

    def validate_application(self,e):
        {'coding':TraceValidator,'summary':SummaryTraceValidator}[e.config['workload']]().validate(e)

    def extra_result(self,folder,config,packets):return {}


def audit(folder,protocol=None):
    folder=Path(folder);config=json.loads((folder/'configuration.json').read_text())
    protocol=protocol or LegacyAuditProtocol()
    assert config['protocol']==protocol.name,'Wrong audit protocol for this packet'
    for path,h in config['source_sha256'].items():assert sha((folder/'source'/path).read_bytes())==h
    p=CATALOG[config['provider']];codec=CODECS[config['provider']]()
    original_journal=json.loads((folder/'budget-journal.json').read_text())
    journal=original_journal
    if (folder/'budget-journal-reconciled.json').exists():
        journal=json.loads((folder/'budget-journal-reconciled.json').read_text())
        assert journal['authorization']==original_journal['authorization']
        assert journal.get('native_tasks')==original_journal.get('native_tasks')
        old={r['id']:r for r in original_journal['requests']};new={r['id']:r for r in journal['requests']}
        assert set(old)==set(new)
        changed=[]
        for identity,row in old.items():
            if row!=new[identity]:
                assert row['settled_usd'] is None and new[identity]['settled_usd'] is not None
                stable=lambda r:{k:v for k,v in r.items() if k not in {'settled_usd','usage','closed_at'}}
                assert stable(row)==stable(new[identity]);changed.append(identity)
        recovered=[json.loads(p.read_text()) for p in (folder/'native-requests').glob('*/reconciliation.json')]
        assert {r['journal_id'] for r in recovered}==set(changed)
        assert all(r['original_budget_sha256']==sha((folder/'budget-journal.json').read_bytes()) for r in recovered)
    protocol.validate_journal(config,journal,folder)
    rows={r['id']:r for r in journal['requests']};assert len(rows)==len(journal['requests'])
    settled=sum((Decimal(r['settled_usd']) for r in rows.values() if r['settled_usd'] is not None),Decimal(0))
    held=sum((Decimal(r['reserved_usd']) for r in rows.values() if r['settled_usd'] is None),Decimal(0))
    assert settled+held<=protocol.ceiling(journal)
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
        expected=codec.payload(p.model,config['system'],history,tools,config['output_limit'])
        protocol.validate_request(body,expected,config,i)
        requests+=1
        reconciled=False
        if (packet/'reconciliation.json').exists():
            recovery=json.loads((packet/'reconciliation.json').read_text())
            assert config['provider']=='openai' and len(responses)==i
            assert receipt.get('status')==200 and receipt.get('error_type')=='ValueError'
            assert 'usage' not in receipt and 'estimated_usd' not in receipt
            assert recovery['usage'].get('write_30m',0)+recovery['usage'].get('write_12h',0)>0
            assert recovery['original_receipt_sha256']==sha((packet/'receipt.json').read_bytes())
            assert recovery['request_sha256']==receipt['request_sha256'] and recovery['response_sha256']==receipt['response_sha256']
            assert recovery['forwarded'] is False and execution['client_returncode']!=0 and i==len(packets)-1
            assert recovery['reason']=='cache-write usage parser stopped before forwarding'
            receipt={**receipt,'usage':recovery['usage'],'estimated_usd':recovery['estimated_usd']};reconciled=True
        if receipt.get('estimated_usd') is None:
            assert row['settled_usd'] is None and row.get('usage') is None, 'Unpriced response must retain its unresolved reservation'
            assert 'usage' not in receipt, 'Unpriced receipt cannot claim accounted usage'
            protocol.unpriced(packet,receipt,config,p)
            assert execution['client_returncode']!=0 and i==len(packets)-1
            continue
        assert receipt.get('status')==200 and row['settled_usd'] is not None
        if not reconciled:assert 'error_type' not in receipt
        response_raw=(packet/'response.json').read_bytes();assert sha(response_raw)==receipt['response_sha256']
        response=json.loads(response_raw);assert response['model']==p.model
        if config['kind']=='actual-provider':
            assert receipt['transport_kind']=='actual-provider' and receipt['endpoint']==p.endpoint
            identity=PROVENANCE[config['provider']](response,receipt,body)
            assert identity not in provider_ids
            assert not any(s in identity.lower() for s in ['fixture','prepared'])
            assert not any(s in (receipt.get('provider_request_id') or '').lower() for s in ['fixture','prepared'])
            provider_ids.add(identity)
        u,cost=protocol.account(p,response,config['output_limit'])
        assert u==receipt['usage']==row['usage']
        assert cost==Decimal(receipt['estimated_usd'])==Decimal(row['settled_usd'])<=Decimal(row['reserved_usd'])
        total+=cost
        for key,value in u.items():usage[key]=usage.get(key,0)+value
        if reconciled:continue
        if not protocol.forwarded(packet,response,u,config,i):
            assert execution['client_returncode']!=0 and i==len(packets)-1 and len(responses)==i
            continue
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
    protocol.validate_application(e)
    e.facts.pop('parents')
    return {'kind':config['kind'],'provider':config['provider'],'model':p.model,'task_id':config['task_id'],
        'client':'python','workload':config['workload'],'mode':config['mode'],'audit_passed':True,
        'estimated_usd':str(total),'usage':usage,'model_requests':requests,'tool_calls':len(dispatches),
        'accounting_complete':not held,'pilot_spent_usd':str(settled),**execution,**e.facts,
        **protocol.extra_result(folder,config,packets)}
