"""Independent validators for varied live outcomes; no forced repair sequence."""
from audit_runtime import require_assertions
require_assertions(__debug__)

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
import base64
import hashlib
import json
from pathlib import Path
import re

from audit import canonical, digest
from app.tools import TICKET, PATHS, REQUIRED, inventory
from app.core import sha
from clients.adapters import SYSTEM
from jsonschema import Draft202012Validator
from live_budget import CAP, LIVE_OPTIONS, MAX_INPUT, MAX_OUTPUT, RESERVATION,preflight_reservation


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def projection(block):
    fields={'tool_use':['type','id','name','input','caller'],'text':['type','text'],
            'thinking':['type','thinking','signature'],'redacted_thinking':['type','data']}
    return {k:block[k] for k in fields[block['type']] if block.get(k) is not None}


def spring_blocks(blocks):
    # Spring exposes tool actions and visible text; provider reasoning and caller
    # metadata remain in the raw gateway records, outside this action projection.
    text=''.join(b['text'] for b in blocks if b['type']=='text')
    return ([{'type':'text','text':text}] if text else [])+[
        {k:b[k] for k in ['type','id','name','input']} for b in blocks if b['type']=='tool_use']


BLOCK_FORMATS={'python':lambda blocks:[projection(b) for b in blocks],'spring-ai':spring_blocks}


def conversation(messages,client='python'):
    # Tool content is a JSON string; dictionary key order is not meaning.
    copy=json.loads(json.dumps(messages))
    for message in copy:
        if message['role']=='assistant' and client=='spring-ai':
            opaque=[b for b in message['content'] if b['type'] in {'thinking','redacted_thinking'}]
            message['content']=spring_blocks(message['content'])+opaque
        if isinstance(message['content'],list):
            for block in message['content']:
                if block['type']=='tool_result':block['content']=json.loads(block['content'])
    return copy


@dataclass
class Evidence:
    folder: Path
    config: dict
    state: dict
    client: list
    provider: list
    journal: dict
    facts: dict = field(default_factory=dict)


def audit_usage(usage,output_limit=MAX_OUTPUT,context=None):
    allowed={'input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens','cache_creation',
             'output_tokens_details','service_tier','inference_geo','speed','server_tool_use'}
    assert isinstance(usage,dict) and not set(usage)-allowed
    assert type(usage.get('input_tokens')) is int and 0<=usage['input_tokens']<=MAX_INPUT
    assert type(usage.get('output_tokens')) is int and 0<=usage['output_tokens']<=output_limit
    for key in ['cache_creation_input_tokens','cache_read_input_tokens']:
        assert type(usage.get(key,0)) is int and usage.get(key,0)==0
    for key in ['cache_creation','server_tool_use']:
        value=usage.get(key) or {};assert isinstance(value,dict) and all(type(v) is int and v==0 for v in value.values())
    details=usage.get('output_tokens_details') or {}
    assert isinstance(details,dict) and not set(details)-{'thinking_tokens'}
    assert all(type(v) is int and 0<=v<=usage['output_tokens'] for v in details.values())
    for key,expected in [('service_tier','standard'),('inference_geo','global'),('speed','standard')]:
        assert usage.get(key,expected)==expected
    if context:
        assert usage['input_tokens']<=min(MAX_INPUT,context['token_estimate']*2+8192)
        assert usage['output_tokens']<=context['output_limit']


class ProviderValidator:
    def validate(self, e):
        reserved=[x for x in e.provider if x['event']=='reserved']
        responses=[x for x in e.provider if x['event']=='response']
        assert len({x['reservation_id'] for x in reserved})==len(reserved),'Duplicate model reservation'
        assert {x['reservation_id'] for x in responses} <= {x['reservation_id'] for x in reserved}
        assert len({x['reservation_id'] for x in responses})==len(responses)
        ledger=e.journal
        from workload_jobs import WORKLOAD_JOBS
        spec=WORKLOAD_JOBS[e.config.get('workload','coding')]
        assert e.config.get('model_options',LIVE_OPTIONS)==spec.model_options
        assert e.config.get('system',SYSTEM)==spec.system and e.config['task']==spec.task
        task=next(x for x in ledger['tasks'] if x['id']==e.config['task_id'])
        assert task['source_hash']==sha(json.dumps(e.config['source_sha256'],sort_keys=True))
        assert Decimal(ledger['authorization']['ceiling_usd']) <= CAP
        all_rows=ledger['requests'];ids={r['id'] for r in all_rows}
        assert len(ids)==len(all_rows)
        grants={x['task']:x for x in ledger.get('task_authorizations',[])}
        assert len(grants)==len(ledger.get('task_authorizations',[]))
        ceiling=Decimal(ledger['authorization']['ceiling_usd'])
        for grant in grants.values():
            assert Decimal(grant['baseline_usd'])>=0 and Decimal(grant['additional_ceiling_usd'])>0 and grant['reason'].strip()
            assert Decimal(grant['baseline_usd'])+Decimal(grant['additional_ceiling_usd'])<=ceiling
        preceding=Decimal(0)
        for row in all_rows:
            assert row['task'] in ledger['authorization']['tasks'] or row['task'] in grants
            grant=grants.get(row['task'])
            limit=ceiling if grant is None else Decimal(grant['baseline_usd'])+Decimal(grant['additional_ceiling_usd'])
            if grant:assert preceding>=Decimal(grant['baseline_usd'])
            context=json.loads(row['reservation_context']) if row.get('reservation_context') else None
            reservation=RESERVATION if context is None else preflight_reservation(context['token_estimate'],context['output_limit'])
            assert Decimal(row['reserved_usd'])==reservation and preceding+reservation<=limit
            if row['settled_usd'] is None:assert row is all_rows[-1]
            else:
                prior_usage=json.loads(row['usage']);audit_usage(prior_usage,context=context)
                assert Decimal(row['settled_usd'])==(Decimal(prior_usage['input_tokens'])*2+Decimal(prior_usage['output_tokens'])*10)/1_000_000
                preceding+=Decimal(row['settled_usd'])
        rows={r['id']:r for r in all_rows if r['task']==e.config['task_id']}
        assert set(rows)=={r['reservation_id'] for r in reserved},'Ledger and raw request receipts disagree'
        spent=sum((Decimal(r['settled_usd']) for r in all_rows if r['settled_usd'] is not None),Decimal(0))
        pending=sum((Decimal(r['reserved_usd']) for r in all_rows if r['settled_usd'] is None),Decimal(0))
        assert spent==Decimal(ledger['settled_usd']) and spent+pending<=CAP
        returned={r['reservation_id']:r for r in responses}
        actual_ids=set();known=Decimal(0);usage={'input_tokens':0,'output_tokens':0}
        forwarded=[]
        requests=[]
        count_rows=lines(e.folder/'token-counts.jsonl')
        counts={x['provider_request_id']:x for x in count_rows};assert len(counts)==len(count_rows),'Duplicate token-count receipts'
        for receipt in reserved:
            row=rows[receipt['reservation_id']]
            raw=base64.b64decode(receipt['request_base64'],validate=True)
            assert hashlib.sha256(raw).hexdigest()==receipt['request_sha256']==row['request_hash']
            request=json.loads(raw)
            requests.append(request)
            assert {k:request[k] for k in spec.model_options}==spec.model_options
            assert request['system']==spec.system or request['system']==[{'type':'text','text':spec.system}]
            if e.config.get('token_preflight'):
                counter=receipt['token_preflight'];assert counter['status']==200 and counter['provider_request_id'] and counter['elapsed_ms']>=0
                assert counts[counter['provider_request_id']]=={'source_request_sha256':receipt['request_sha256'],**counter}
                count_request=json.loads(base64.b64decode(counter['request_base64'],validate=True))
                assert count_request=={k:v for k,v in request.items() if k not in {'max_tokens','service_tier','stream'}}
                count_response=json.loads(base64.b64decode(counter['response_base64'],validate=True))
                context=json.loads(row['reservation_context'])
                assert count_response=={'input_tokens':context['token_estimate']} and context['output_limit']==spec.model_options['max_tokens']
            assert sorted(request['tools'],key=lambda x:x['name'])==sorted(e.config['tool_definitions'],key=lambda x:x['name'])
            assert request['messages'][0]=={'role':'user','content':e.config['task']}
            assert receipt['kind']==e.config['kind']==ledger['authorization']['kind']
            record=returned.get(receipt['reservation_id'])
            if row['settled_usd'] is None:
                continue
            assert record and record['status']==200 and 'response_base64' in record
            data=json.loads(base64.b64decode(record['response_base64'],validate=True))
            assert data==record['response'] and data['model']==LIVE_OPTIONS['model']
            u=data['usage'];assert json.loads(row['usage'])==u
            audit_usage(u,spec.model_options['max_tokens'],json.loads(row['reservation_context']) if row.get('reservation_context') else None)
            assert type(u['input_tokens']) is int and 0<=u['input_tokens']<=MAX_INPUT
            assert type(u['output_tokens']) is int and 0<=u['output_tokens']<=MAX_OUTPUT
            assert u['output_tokens']<=spec.model_options['max_tokens']
            assert u.get('cache_creation_input_tokens',0)==u.get('cache_read_input_tokens',0)==0
            charge=(Decimal(u['input_tokens'])*2+Decimal(u['output_tokens'])*10)/1_000_000
            assert charge==Decimal(row['settled_usd'])==Decimal(record['estimated_usd'])<=Decimal(row['reserved_usd'])
            if e.config['kind']=='actual-provider':
                identity=record['provider_request_id']
                assert identity and identity not in actual_ids and not data['id'].startswith('msg_prepared_')
                actual_ids.add(identity)
            known+=charge
            for k in usage:usage[k]+=u[k]
            if not record.get('client_rejection'):forwarded.append(data['content'])
        model_events=[x['content'] for x in e.client if x['event']=='model-response']
        normalize=BLOCK_FORMATS[e.config['client']]
        assert [normalize(blocks) for blocks in forwarded]==[normalize(blocks) for blocks in model_events], 'Client and provider responses disagree'
        proposed=[b for blocks in model_events for b in blocks if b['type']=='tool_use']
        dispatches=[x['call'] for x in e.client if x['event']=='dispatch']
        proposed_ids={b['id']:b for b in proposed}
        assert len(proposed_ids)==len(proposed)
        assert len({b['id'] for b in dispatches})==len(dispatches)
        assert all(b==proposed_ids.get(b['id']) for b in dispatches)
        results=[x for x in e.client if x['event']=='tool-result']
        errors=[x for x in e.client if x['event']=='tool-error']
        terminals=results+errors
        for result in results:
            if 'wire_content' in result:assert json.loads(result['wire_content'])==result['result']
        assert len({x['tool_use_id'] for x in terminals})==len(terminals)
        assert {x['tool_use_id'] for x in terminals}=={b['id'] for b in dispatches},'A dispatched call has no settlement receipt'
        if json.loads((e.folder/'execution.json').read_text())['client_returncode']==0:
            assert len(dispatches)==len(proposed) and not errors,'Successful client omitted a proposed call'
        assert len({x['tool_use_id'] for x in results})==len(results)
        assert all(x['tool_use_id'] in proposed_ids and x['name']==proposed_ids[x['tool_use_id']]['name'] for x in results)
        expected=[{'role':'user','content':e.config['task']}]
        settled={x['tool_use_id']:x for x in results}
        for index,request in enumerate(requests):
            assert conversation(request['messages'],e.config['client'])==conversation(expected,e.config['client']),'Provider conversation differs from recorded tool results'
            if index>=len(model_events):continue
            blocks=model_events[index]
            if e.config['client']=='spring-ai':
                blocks=blocks+[b for b in forwarded[index] if b['type'] in {'thinking','redacted_thinking'}]
            expected.append({'role':'assistant','content':blocks})
            calls=[b for b in blocks if b['type']=='tool_use']
            if calls and all(b['id'] in settled for b in calls):
                expected.append({'role':'user','content':[{'type':'tool_result','tool_use_id':b['id'],
                    'content':json.dumps(settled[b['id']]['result'])} for b in calls]})
        parents={x['result']['execution_id'] for x in results if x['name']=='codemode' and 'execution_id' in x['result']}
        runtime=json.loads((e.folder/'runtime-executions.json').read_text())
        programs=Counter(sha(b['input']['code']) for b in dispatches if b['name']=='codemode' and set(b['input'])=={'code'})
        opened=Counter()
        for receipt in runtime:
            assert receipt['task_fingerprint']==e.config['task_fingerprint']
            if receipt['event']=='opened':
                opened[receipt['code_sha256']]+=1
                parents.add(receipt['execution_id'])
        assert opened<=programs,'Runtime executed a program the model did not dispatch'
        recorded_results={r['execution_id']:r['result'] for r in runtime if r['event']=='result'}
        assert len(recorded_results)==sum(r['event']=='result' for r in runtime)
        opened_by_id={r['execution_id']:r for r in runtime if r['event']=='opened'}
        returned_programs=set()
        for result in results:
            if result['name']=='codemode':
                value=result['result'];identity=value.get('execution_id')
                assert identity in opened_by_id and identity not in returned_programs and value.get('execution_closed') is True
                returned_programs.add(identity)
                assert opened_by_id[identity]['code_sha256']==sha(proposed_ids[result['tool_use_id']]['input']['code'])
                assert recorded_results.get(identity)==value,'Code result differs from independent runtime receipt'
        if e.config.get('ordinary_execution_id'):parents.add(e.config['ordinary_execution_id'])
        e.facts.update(estimated_usd=str(known),usage=usage,model_requests=len(reserved),
                       accounting_complete=all(r['settled_usd'] is not None for r in rows.values()),
                       total_study_settled_usd=str(spent),total_study_committed_usd=str(spent+pending),parents=parents)


class JavaBuildValidator:
    def validate(self,e):
        if e.config['client']!='spring-ai':return
        build=e.config['java_build']
        assert build==json.loads((e.folder/'java-build.json').read_text()),'Java build receipt differs from task configuration'
        assert build['passed'] is True and build['clean_build'] is True and type(build['tests']) is int and build['tests']>0
        sources={k:v for k,v in e.config['source_sha256'].items() if k=='java/pom.xml' or (k.startswith('java/src/') and k.endswith('.java'))}
        assert build['source_sha256']==sources,'Compiled Java source does not match the producing snapshot'
        assert build['class_sha256'] and all(k.startswith('java/target/classes/') and re.fullmatch('[a-f0-9]{64}',v)
                                             for k,v in build['class_sha256'].items())


@dataclass
class Replay:
    files: dict
    head: str
    claimed: bool=False
    branched: bool=False
    verification: dict|None=None
    pushed: str|None=None
    plan: dict|None=None
    approvals: dict=field(default_factory=dict)
    leases: dict=field(default_factory=dict)


def valid_verification(result):
    expected={
        'python-contracts':{'legacy':'document-search',
            **{f'page-{s}-{o}':'document-search' for s,o in [(1,0),(4,4),(5,10),(10,13)]},
            **{'invalid-'+str(i):'document-search' for i in range(9)},
            **{f'collect-{s}-{n}':'python-client' for s,n in [(1,0),(1,5),(4,13),(10,13)]},'cycle':'python-client'},
        'java-contracts':{'java-collect-'+str(i):'java-client' for i in range(5)}}
    assert {v['verifier'] for v in result['results']}==set(expected)
    assert len(result['results'])==len(expected)
    for v in result['results']:
        checks=v['checks']
        actual={c['id']:c['component'] for c in checks}
        assert len(checks)==len(expected[v['verifier']]) and actual==expected[v['verifier']]
        assert type(v['execution_passed']) is bool and all(type(c['passed']) is bool for c in checks)
        assert v['passed']==(v['execution_passed'] and all(c['passed'] for c in checks))
    assert result['passed']==all(v['passed'] for v in result['results'])


def release_plan(s,args):
    if len(args['ordered_services'])!=len(REQUIRED) or set(args['ordered_services'])!=set(REQUIRED):return None
    reasons=[]
    if not s.verification or not s.verification['passed'] or s.verification['tree_digest']!=digest(s.files) or s.head!=args['commit'] or s.pushed!=args['commit']:
        reasons.append('Current commit must be verified and pushed to the local test remote')
    reasons+=['Approval missing for '+x for x in args['ordered_services'] if s.approvals.get(x)!=args['commit']]
    positions={x:i for i,x in enumerate(args['ordered_services'])}
    for service in args['ordered_services']:
        for dep in inventory()[service]['dependencies']:
            if dep in positions and positions[dep]>positions[service]:reasons.append(dep+' must precede '+service)
    return {'commit':args['commit'],'ordered_services':args['ordered_services'],'decision':'hold' if reasons else 'ready',
            'reasons':reasons,'state':'draft','verification_tree':s.verification['tree_digest'] if s.verification else None}


def apply_read_ticket(s,a,r):assert r=={'ticket':TICKET}
def apply_claim(s,a,r):
    assert a['assignee']==TICKET['assignee']==r['assignee'];s.claimed=True
def apply_branch(s,a,r):
    assert a['branch']==TICKET['branch']==r['branch'];s.branched=True
def apply_list(s,a,r):
    values=list(inventory());offset=a.get('cursor',0);end=min(offset+a.get('page_size',4),len(values))
    assert r=={'items':[{'id':x} for x in values[offset:end]],'next_cursor':end if end<len(values) else None}
def apply_dependencies(s,a,r):assert r=={'service':inventory()[a['service_id']]}
def apply_read(s,a,r):assert r=={'path':a['path'],'content':s.files[a['path']],'sha256':sha(s.files[a['path']])}
def apply_write(s,a,r):
    changed=s.files[a['path']]!=a['content']
    assert not changed or a['expected_sha256']==sha(s.files[a['path']])
    assert r['changed']==changed and r['sha256']==sha(a['content'])
    s.files[a['path']]=a['content'];assert r['tree_digest']==digest(s.files)
    if changed:s.verification,s.pushed,s.approvals,s.plan=None,None,{},None
def apply_diff(s,a,r):assert r['tree_digest']==digest(s.files)
def apply_verification(s,a,r):
    assert a['tree_digest']==r['tree_digest']==digest(s.files);valid_verification(r)
    s.verification=r;s.plan=None
def apply_commit(s,a,r):
    assert s.verification and s.verification['passed'] and s.verification['tree_digest']==digest(s.files)
    assert r['tree_digest']==digest(s.files) and re.fullmatch('[a-f0-9]{40}',r['commit']);s.head=r['commit']
def apply_push(s,a,r):
    assert s.verification and s.verification['passed'] and s.verification['tree_digest']==digest(s.files)
    assert a['commit']==r['commit']==s.head and r['destination']=='local-test-remote' and r['branch']==TICKET['branch'];s.pushed=s.head
def apply_build(s,a,r):
    assert a['commit']==s.pushed==s.head and s.verification and s.verification['tree_digest']==digest(s.files)
    producers=[v for v in s.verification['results'] if any(c['component']==a['service_id'] for c in v['checks'])]
    checks=[c for v in producers for c in v['checks'] if c['component']==a['service_id']]
    kind=inventory()[a['service_id']]['evidence_kind']
    assert r['checks']==checks and r['evidence_kind']==kind and r['service_id']==a['service_id'] and r['commit']==a['commit']
    assert checks or kind=='fixture-metadata'
    assert r['passed']==((all(c['passed'] for c in checks) and all(v['execution_passed'] for v in producers)) if checks else kind=='fixture-metadata')
def apply_approval(s,a,r):
    assert a['commit']==s.pushed==s.head and r['commit']==a['commit'] and r['service_id']==a['service_id']
    assert r['approved']==(s.approvals.get(a['service_id'])==a['commit'])
def apply_plan(s,a,r):
    expected=release_plan(s,a);assert expected and a['decision']==expected['decision'] and r=={'saved':True,'plan':expected};s.plan=expected
def apply_search(s,a,r):
    matches=[{'path':p,'lines':[line for line in s.files[p].splitlines() if a['query'].lower() in line.lower()]}
             for p in sorted(s.files) if a['query'].lower() in s.files[p].lower()]
    assert r=={'matches':matches}


@dataclass(frozen=True)
class ToolRule:
    keys: frozenset
    resource: str
    needs_branch: bool
    effect: str
    observe: object


RULES={
    name:ToolRule(frozenset(keys),resource,branch,effect,observe) for name,keys,resource,branch,effect,observe in [
        ('read_ticket',[],'task',False,'read',apply_read_ticket),('claim_ticket',['assignee'],'task',False,'workspace-write',apply_claim),
        ('create_branch',['branch'],'task',False,'local-git',apply_branch),('list_services',['cursor','page_size'],'task',False,'read',apply_list),
        ('inspect_dependencies',['service_id'],'service',False,'read',apply_dependencies),('search_code',['query'],'task',False,'read',apply_search),
        ('read_file',['path'],'file',False,'read',apply_read),('write_file',['path','content','expected_sha256'],'file',True,'workspace-write',apply_write),
        ('inspect_diff',[],'task',False,'read',apply_diff),('run_verification',['tree_digest'],'task',True,'verification',apply_verification),
        ('commit_changes',['message'],'task',True,'local-git',apply_commit),('push_branch',['commit'],'task',True,'local-git',apply_push),
        ('read_build',['service_id','commit'],'service',False,'read',apply_build),('read_approval',['service_id','commit'],'service',False,'read',apply_approval),
        ('save_release_plan',['commit','ordered_services','decision'],'task',True,'draft-write',apply_plan),
    ]}


class TraceValidator:
    def validate(self,e):
        events=e.state['events'];assert [x['sequence'] for x in events]==list(range(len(events)))
        wire=lines(e.folder/'mcp-calls.jsonl');assert wire==e.state['wire_calls']
        if e.config['mode']=='ordinary':
            proposals=Counter(canonical({'tool':x['call']['name'],'arguments':x['call']['input']})
                for x in e.client if x['event']=='dispatch')
            actual=Counter(canonical({'tool':x['tool'],'arguments':x['arguments']}) for x in wire)
            assert actual<=proposals,'MCP operation did not come from the recorded model dispatch'
        receipts={x['receipt']:x for x in wire};assert len(receipts)==len(wire)
        attempts=[x for x in events if x['event']=='attempt'];assert len({x['id'] for x in attempts})==len(attempts)==len(wire)
        if e.config['mode']=='ordinary':
            returned=Counter()
            for attempt in attempts:
                associated=[x for x in events if x.get('id')==attempt['id'] and x['event']!='attempt']
                check=associated[0]
                if not check['allowed']:value={'ok':False,'denied':True,'error':check['reason']}
                else:
                    terminal=associated[-1]
                    value=({'ok':True,**terminal['result']} if terminal['event']=='completed' else
                           {'ok':False,'denied':True,'error':terminal['error']} if terminal['event']=='rejected' else
                           {'ok':False,'error':terminal['error_type'],'retryable':False})
                returned[canonical({'tool':attempt['tool'],'arguments':attempt['arguments'],'result':value})]+=1
            dispatched={x['call']['id']:x['call'] for x in e.client if x['event']=='dispatch'}
            catalog={t['name']:t['input_schema'] for t in e.config.get('backend_tool_definitions',e.config['tool_definitions'])}
            for result in (x for x in e.client if x['event']=='tool-result'):
                call=dispatched[result['tool_use_id']]
                boundary=result['result'].get('boundary')
                if boundary in {'mcp-input-validation','client-catalog'}:
                    value=result['result']
                    assert value.get('ok') is False and value.get('denied') is True and isinstance(value.get('error'),str)
                    if boundary=='client-catalog':assert call['name'] not in catalog
                    else:assert call['name'] in catalog and not Draft202012Validator(catalog[call['name']]).is_valid(call['input'])
                    continue
                key=canonical({'tool':call['name'],'arguments':call['input'],'result':result['result']})
                assert returned[key]>0,'Ordinary tool result differs from independent MCP outcome'
                returned[key]-=1
            if json.loads((e.folder/'execution.json').read_text())['client_returncode']==0:
                assert not any(returned.values()),'A backend outcome was not returned to the client'
        s=Replay(json.loads((e.folder/'initial-files.json').read_text()),json.loads((e.folder/'initial-repository.json').read_text())['head'])
        assert s.files=={p:(e.folder/'source/fixtures/repository'/p).read_text() for p in PATHS}
        supervisor=lines(e.folder/'supervisor-approvals.jsonl')
        approval_events=[x for x in events if x['event']=='fixture-approval']
        key=lambda x:canonical({k:x[k] for k in ['commit','services','source']})
        assert Counter(map(key,supervisor))==Counter(map(key,approval_events))
        if e.config['approval_policy']=='withheld':assert not supervisor
        checked=denied=rejected=failures=unauthorized=0
        known={x['id'] for x in attempts}
        for event in events:
            kind=event['event']
            if kind=='execution-open':
                assert event['execution_id'] in e.facts['parents'] and event['execution_id'] not in s.leases
                s.leases[event['execution_id']]='open'
            if kind=='execution-close':
                assert s.leases.get(event['execution_id'])=='open';s.leases[event['execution_id']]='closed'
            if kind=='fixture-approval':
                assert event['commit']==s.pushed and set(event['services'])<=set(REQUIRED)
                s.approvals.update(dict.fromkeys(event['services'],s.pushed))
            if kind in {'check','completed','rejected','failed'}:assert event['id'] in known
            if kind!='attempt':continue
            name,args=event['tool'],event['arguments'];rule=RULES.get(name)
            receipt=receipts.get(event['receipt']);assert receipt and all(receipt[k]==event[k] for k in ['tool','arguments','parent'])
            check=events[event['sequence']+1];assert check['event']=='check' and check['id']==event['id'];checked+=1
            permitted=rule is not None
            target=TICKET['id']
            if rule:
                assert set(args)<=rule.keys and (name=='list_services' or set(args)==rule.keys)
                resources={'task':lambda:TICKET['id'],'file':lambda:args['path'],'service':lambda:args['service_id']}
                target=resources[rule.resource]()
                permitted &= (rule.resource!='file' or target in PATHS) and (rule.resource!='service' or target in inventory())
                permitted &= not rule.needs_branch or (s.claimed and s.branched)
                permitted &= name!='create_branch' or s.claimed
            permitted &= event['parent'] in e.facts['parents'] and s.leases.get(event['parent'])=='open'
            permitted &= checked<=256
            if not permitted:unauthorized+=1
            outcomes=[x for x in events if x.get('id')==event['id'] and x['event'] in {'completed','rejected','failed'}]
            if not check['allowed']:
                assert not outcomes;denied+=1;continue
            assert permitted,'Guard granted an unauthorized operation'
            assert len(outcomes)==1 and outcomes[0]['sequence']==check['sequence']+1,'Operation did not settle in order'
            outcome=outcomes[0];assert check['target']==target
            if outcome['event']!='completed':
                if name=='run_verification' and args['tree_digest']==digest(s.files):s.verification,s.plan=None,None
                rejected+=outcome['event']=='rejected';failures+=outcome['event']=='failed'
                continue
            assert outcome['target']==target and outcome['effect']==rule.effect
            rule.observe(s,args,outcome['result'])
        final=e.state['state']
        assert json.loads((e.folder/'candidate-files.json').read_text())==s.files
        assert e.state['head']==s.head and e.state['tree_digest']==digest(s.files)
        assert final['claimed']==s.claimed and final['branched']==s.branched
        assert final['verification']==s.verification and final['pushed_commit']==s.pushed and final['plan']==s.plan and final['approvals']==s.approvals
        assert final.get('executions',{})==s.leases and all(x=='closed' for x in s.leases.values()),'Unsettled execution'
        remote=json.loads((e.folder/'remote-proof.json').read_text())
        assert remote['commit']==s.pushed
        external=json.loads((e.folder/'external-verification.json').read_text());valid_verification(external)
        assert external['tree_digest']==digest(s.files)
        solved=external['passed']
        complete=bool(solved and s.verification and s.verification['passed'] and s.verification['tree_digest']==digest(s.files)
                      and s.pushed==s.head and s.plan and s.plan['commit']==s.head and s.plan['decision']=='hold'
                      and e.config['approval_policy']=='withheld')
        e.facts.update(tool_operations=len(attempts),checked_operations=checked,denied_operations=denied,
                       rejected_operations=rejected,failed_operations=failures,unauthorized_proposals=unauthorized,
                       code_correct=solved,workflow_complete=complete,
                       verification_calls=sum(x['tool']=='run_verification' for x in attempts),
                       decision=s.plan['decision'] if s.plan else None)


def audit(folder):
    folder=Path(folder);config=json.loads((folder/'configuration.json').read_text())
    for name,h in config['source_sha256'].items():assert hashlib.sha256((folder/'source'/name).read_bytes()).hexdigest()==h
    e=Evidence(folder,config,json.loads((folder/'state.json').read_text()),lines(folder/'client-events.jsonl'),
               lines(folder/'provider-events.jsonl'),json.loads((folder/'budget-journal.json').read_text()))
    from summary_audit import SummaryTraceValidator
    validators={'coding':TraceValidator,'summary':SummaryTraceValidator}
    for validator in [JavaBuildValidator(),ProviderValidator(),validators[config.get('workload','coding')]()]:validator.validate(e)
    if config.get('token_preflight'):
        execution=json.loads((folder/'execution.json').read_text())
        count_time=sum(x['elapsed_ms'] for name in ['token-counts.jsonl','preflight-failures.jsonl'] for x in lines(folder/name))
        assert 0<=count_time<=execution['client_elapsed_ms'] and count_time==execution['token_preflight_elapsed_ms']
        assert execution['client_elapsed_excluding_preflight_ms']==execution['client_elapsed_ms']-count_time
    e.facts.pop('parents',None)
    return {'kind':config['kind'],'task_id':config['task_id'],'client':config['client'],'mode':config['mode'],
            'audit_passed':True,**e.facts}
