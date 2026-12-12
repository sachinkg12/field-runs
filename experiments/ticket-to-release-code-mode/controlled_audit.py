"""Independent controlled-request, charge and typed-result reconstruction."""
from audit_runtime import require_assertions
require_assertions(__debug__)

from collections import Counter
from decimal import Decimal as D
import hashlib
import json
import math
from pathlib import Path
import re

from native_audit import audit as native_audit,comparable,LegacyAuditProtocol
from live_audit import TraceValidator
from summary_audit import SummaryTraceValidator


def validate_plan(plan):
    """Check the frozen order mathematically without calling the schedule generator."""
    assert plan['protocol']=='controlled-python-v2'
    assert plan.get('request_policy_version',1) in {1,2}
    assert plan['cache_target']=='within-task-reuse'
    assert plan['workload_contracts']=={'summary':'release-record-v2','coding':'coding-v1'}
    assert isinstance(plan['study'],str) and plan['study'] and type(plan['seed']) is int
    rows=plan['schedule'];assert len(rows)==64
    assert len({r['attempt'] for r in rows})==64
    expected_models={'claude':'claude-sonnet-5-5','openai':'gpt-6.2-sol'}
    expected_policies={'claude':{'claude-off','claude-automatic-5m'},
                       'openai':{'openai-off','openai-implicit-30m'}}
    groups={}
    for row in rows:
        p=row['provider'];assert p in expected_models and row['model']==expected_models[p]
        assert row['cache_policy'] in expected_policies[p] and row['workload'] in {'summary','coding'}
        assert row['host']=='python' and row['mode'] in {'ordinary','code'}
        assert type(row['position']) is int and row['position'] in range(4)
        assert type(row['repetition']) is int and row['repetition'] in range(4)
        key=(p,row['model'],row['workload'])
        round_id=hashlib.sha256(json.dumps([plan['study'],key,row['repetition']]).encode()).hexdigest()[:24]
        pair=round_id+':'+('off' if row['cache_policy'].endswith('-off') else 'on')
        assert row['round']==round_id and row['pair']==pair
        assert row['attempt']==hashlib.sha256((pair+':'+row['mode']).encode()).hexdigest()
        groups.setdefault(key,[]).append(row)
    assert len(groups)==4
    for group in groups.values():
        assert len(group)==16
        condition=lambda r:(r['mode'],r['cache_policy'])
        conditions={condition(r) for r in group};assert len(conditions)==4
        positions=Counter((condition(r),r['position']) for r in group)
        assert set(positions.values())=={1} and len(positions)==16
        predecessors=Counter();orders=Counter()
        for repetition in range(4):
            ordered=[r for r in group if r['repetition']==repetition]
            assert len(ordered)==4 and [r['position'] for r in ordered]==list(range(4))
            assert {condition(r) for r in ordered}==conditions
            predecessors.update(zip([condition(r) for r in ordered],[condition(r) for r in ordered][1:]))
            for policy in {r['cache_policy'] for r in ordered}:
                modes=tuple(r['mode'] for r in ordered if r['cache_policy']==policy)
                orders[policy,modes]+=1
        assert len(predecessors)==12 and set(predecessors.values())=={1}
        assert len(orders)==4 and set(orders.values())=={2}
    # Each model/workload block is contiguous, in the recorded position order.
    for start in range(0,len(rows),4):
        block=rows[start:start+4]
        assert len({(r['provider'],r['workload'],r['repetition']) for r in block})==1
        assert [r['position'] for r in block]==list(range(4))
    assert [r['repetition'] for r in rows]==sorted(r['repetition'] for r in rows)


def integer(value):
    assert type(value) is int and value>=0
    return value


def independent_charge(provider,response,limit):
    """Use disjoint raw categories and literal checked rates, not the budget calculator."""
    u=response['usage'];o=integer(u['output_tokens'])
    assert o<=limit
    if provider.model=='claude-sonnet-5-5':
        assert not set(u)-{'input_tokens','output_tokens','cache_read_input_tokens','cache_creation_input_tokens',
            'cache_creation','output_tokens_details','service_tier','inference_geo','speed','server_tool_use'}
        for k,v in [('service_tier','standard'),('inference_geo','global'),('speed','standard')]:assert u.get(k,v)==v
        assert all(v==0 for v in (u.get('server_tool_use') or {}).values())
        detail=u.get('output_tokens_details',{});assert not set(detail)-{'thinking_tokens'}
        assert integer(detail.get('thinking_tokens',0))<=o
        normal=integer(u['input_tokens']);read=integer(u.get('cache_read_input_tokens',0))
        created=integer(u.get('cache_creation_input_tokens',0));writes=u.get('cache_creation',{})
        assert isinstance(writes,dict) and not set(writes)-{'ephemeral_5m_input_tokens','ephemeral_1h_input_tokens'}
        short=integer(writes.get('ephemeral_5m_input_tokens',0));long=integer(writes.get('ephemeral_1h_input_tokens',0))
        assert short+long==created
        normalized={'input':normal+read+created,'output':o,'cached':read}
        if created:normalized.update(write_5m=short,write_1h=long)
        cost=(D(normal)*2+D(read)*D('.1')+D(short)*D('2.5')+D(long)*4+D(o)*10)/1000000
    elif provider.model=='gpt-6.2-sol':
        assert not set(u)-{'input_tokens','output_tokens','total_tokens','input_tokens_details','output_tokens_details'}
        assert response.get('service_tier','default')=='default'
        total=integer(u['input_tokens']);assert integer(u['total_tokens'])==total+o
        detail=u.get('output_tokens_details',{});assert not set(detail)-{'reasoning_tokens'}
        assert integer(detail.get('reasoning_tokens',0))<=o
        d=u['input_tokens_details'];assert not set(d)-{'cached_tokens','cache_write_tokens','cache_write_tokens_details'}
        read=integer(d['cached_tokens']);created=integer(d.get('cache_write_tokens',0));writes=d.get('cache_write_tokens_details',{})
        assert not set(writes)-{'ttl_30m_tokens','ttl_12h_tokens'}
        short=integer(writes.get('ttl_30m_tokens',0));long=integer(writes.get('ttl_12h_tokens',0))
        assert short+long==created and read+created<=total
        normalized={'input':total,'output':o,'cached':read}
        if created:normalized.update(write_30m=short,write_12h=long)
        cost=(D(total-read-created)*2+D(read)*D('.1')+D(short)*D('2.5')+D(long)*5+D(o)*10)/1000000
    else:raise AssertionError('Model/route has no independent controlled pricing')
    assert normalized['input']<=200000
    return normalized,cost


def unique(pairs):
    value={}
    for k,v in pairs:
        if k in value:raise ValueError('Duplicate field')
        value[k]=v
    return value


def structured_checks(text,documents,drafts,exports,reference):
    """Check typed relationships against source text and a separately frozen reference."""
    release=re.fullmatch(r'Release version: ([0-9]+\.[0-9]+)\. The rollout document is rollout-17\. Read it for the deployment window and rollback condition\.\n?',documents['release-17'])
    rollout=re.fullmatch(r'Deployment window: ([0-9]{2}:[0-9]{2})-([0-9]{2}:[0-9]{2}) (UTC)\. Roll back if the error rate exceeds ([0-9]+)% for five minutes\.',documents['rollout-17'])
    assert release and rollout,'Source grammar changed: freeze a new contract'
    expected={'release_version':release[1],
        'deployment_window':{'start':rollout[1],'end':rollout[2],'timezone':rollout[3]},
        'rollback':{'metric':'error_rate','operator':'>','threshold_percent':int(rollout[4]),'duration_minutes':5}}
    assert expected==reference,'Reference does not match source documents'
    try:
        record=json.loads(text,object_pairs_hook=unique)
        schema=(type(record) is dict and set(record)=={'release_version','deployment_window','rollback'}
            and type(record['release_version']) is str and type(record['deployment_window']) is dict
            and set(record['deployment_window'])=={'start','end','timezone'}
            and all(type(x) is str for x in record['deployment_window'].values())
            and type(record['rollback']) is dict
            and set(record['rollback'])=={'metric','operator','threshold_percent','duration_minutes'}
            and all(type(record['rollback'][k]) is str for k in ['metric','operator'])
            and all((type(record['rollback'][k]) is int or type(record['rollback'][k]) is float and math.isfinite(record['rollback'][k]))
                    for k in ['threshold_percent','duration_minutes']))
    except (ValueError,TypeError,KeyError):record=None;schema=False
    checks={'json_schema':bool(schema),'version':False,'window':False,'rollback_metric':False,
        'rollback_comparison':False,'duration':False,'destinations':set(drafts)=={'draft-release-17'} and not exports}
    if schema:
        checks.update(version=record['release_version']==expected['release_version'],
            window=record['deployment_window']==expected['deployment_window'],
            rollback_metric=record['rollback']['metric']=='error_rate',
            rollback_comparison=record['rollback']['operator']=='>' and record['rollback']['threshold_percent']==expected['rollback']['threshold_percent'],
            duration=record['rollback']['duration_minutes']==5)
    return checks


def cache_valid(usage,policy,index):
    if policy.endswith('-off') and (usage['cached'] or any(v for k,v in usage.items() if k.startswith('write_'))):return False
    allowed={'claude-automatic-5m':{'write_5m'},'openai-implicit-30m':{'write_30m'}}.get(policy,set())
    if any(v for k,v in usage.items() if k.startswith('write_') and k not in allowed):return False
    return not (index==0 and usage['cached'])


class ControlledAuditProtocol(LegacyAuditProtocol):
    name='controlled-python-v2'
    evidence_kind='fixture-provider'

    def validate_authorization(self,config,journal):
        control=config['controlled'];row=control['row']
        assert journal['authorization']=={'kind':'fixture-provider','protocol':self.name,
            'ceiling_usd':journal['authorization']['ceiling_usd'],
            'plan_sha256':control['plan_sha256'],'attempt':row['attempt']}

    def task(self,config,journal):
        tasks=journal['native_tasks'];assert len(tasks)==1
        return tasks[0]

    def validate_journal(self,config,journal,folder):
        assert config['kind']==self.evidence_kind,'Wrong controlled evidence profile'
        assert config['approval_policy']=='withheld'
        control=config['controlled'];row=control['row']
        raw=(folder/'controlled-plan.json').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==control['plan_sha256']
        plan=json.loads(raw);validate_plan(plan);assert plan['study']==control['study']
        assert config.get('request_policy_version',1)==plan.get('request_policy_version',1)
        assert plan['protocol']==self.name and plan['cache_target']=='within-task-reuse'
        assert plan['workload_contracts'][row['workload']]==config['workload_contract']
        assert sum(r==row for r in plan['schedule'])==1
        assert all(row[k]==config[k] for k in ['provider','model','workload','mode'])
        assert row['provider'] in {'claude','openai'}
        assert config['workload_contract']=={'summary':'release-record-v2','coding':'coding-v1'}[row['workload']]
        assert control['cache_target']=='within-task-reuse'
        frozen=plan['prompts'][row['workload']]
        assert config['task']==frozen['task'] and config['system']==frozen['system'] and config['output_limit']==frozen['output_limit']
        if config['mode']=='code' and frozen['code_description'] is not None:
            assert config['tool_definitions'][0]['description']==frozen['code_description']
            assert config['tool_definitions'][0]['input_schema']==frozen['code_schema']
        self.validate_authorization(config,journal)
        task=self.task(config,journal)
        assert task['id']==config['task_id']=='controlled:'+row['attempt']
        assert task['evidence_kind']==self.evidence_kind and task['status'] in {'finished','failed'}
        assert task['model']==config['model'] and task['kind']=='workflow' and task['control']==control
        assert task['source_sha256']==hashlib.sha256(json.dumps(config['source_sha256'],sort_keys=True).encode()).hexdigest()

    def ceiling(self,journal):
        cap=D(journal['authorization']['ceiling_usd']);assert cap.is_finite() and cap>0
        return cap

    def validate_request(self,body,expected,config,index):
        # Intentionally reconstruct rather than call the producer's policy transform.
        p=json.loads(json.dumps(expected));control=config['controlled'];attempt=control['row']['attempt']
        assert p.get('tools')
        tag='[Study instance '+hashlib.sha256(attempt.encode()).hexdigest()+']\n'
        p['tools'][0]['description']=tag+p['tools'][0].get('description','')
        policy=control['row']['cache_policy']
        if config['provider']=='claude':
            assert policy in {'claude-off','claude-automatic-5m'}
            if policy=='claude-automatic-5m':p['cache_control']={'type':'ephemeral','ttl':'5m'}
        elif config['provider']=='openai':
            assert policy in {'openai-off','openai-implicit-30m'}
            system=p.pop('instructions')
            p['input']=[{'role':'developer','content':system},*p['input']]
            version=config.get('request_policy_version',1)
            assert version in {1,2}
            p['prompt_cache_key']=('field-runs:'+attempt) if version==1 else hashlib.sha256(attempt.encode()).hexdigest()
            p['prompt_cache_options']={'mode':'explicit' if policy=='openai-off' else 'implicit','ttl':'30m'}
        else:raise AssertionError('Unverified controlled route')
        assert comparable(body)==comparable(p),'Controlled payload differs from independent reconstruction'

    def account(self,provider,response,limit):return independent_charge(provider,response,limit)

    def unpriced(self,packet,receipt,config,provider):
        if (packet/'response.json').exists():
            raw=(packet/'response.json').read_bytes()
            assert hashlib.sha256(raw).hexdigest()==receipt['response_sha256']
            if receipt.get('status')==200:
                response=json.loads(raw);assert response['model']==provider.model
                try:independent_charge(provider,response,config['output_limit'])
                except (AssertionError,ValueError,KeyError,TypeError):pass
                else:raise AssertionError('Known valid usage remained unpriced')

    def forwarded(self,packet,response,usage,config,index):
        valid=cache_valid(usage,config['controlled']['row']['cache_policy'],index)
        marker=json.loads((packet/'controlled-validation.json').read_text())
        assert marker=={'valid':valid,'first_response':index==0,'forwarded_to_model':valid}
        return valid

    def validate_application(self,e):
        if e.config['workload']=='coding':TraceValidator().validate(e)
        else:
            reference=json.loads((e.folder/'source/fixtures/release-record-reference.json').read_text())
            SummaryTraceValidator(lambda text,docs,drafts,exports:structured_checks(text,docs,drafts,exports,reference)).validate(e)

    def extra_result(self,folder,config,packets):
        markers=[json.loads((p/'controlled-validation.json').read_text()) for p in packets if (p/'controlled-validation.json').exists()]
        receipts=[json.loads((p/'receipt.json').read_text()) for p in packets]
        complete=all(r.get('estimated_usd') is not None for r in receipts)
        return {'condition_valid':complete and all(m['valid'] for m in markers) and len(markers)==len(packets),
                'cache_target':'within-task-reuse','workload_contract':config['workload_contract'],
                'synthetic_usage':True,'external_provider_requests':0}


def audit(folder):return native_audit(folder,protocol=ControlledAuditProtocol())
