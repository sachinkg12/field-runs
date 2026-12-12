"""Opt-in execution and reconstruction of the frozen 64-task comparison."""
from audit_runtime import require_assertions
require_assertions(__debug__)

import argparse
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path

from credential_smoke import clone
from controlled_audit import ControlledAuditProtocol,validate_plan
from controlled_runner import ControlledProfile
from controlled_smoke import SmokeBudget,check_journal_path,digest,initialize_live_journal,remaining_grants,cache_observation
from native_audit import audit as reconstruct
from native_pilot import workflow
from reproduce import hashes
from transport import save

OUTPUT_LIMITS={'summary':2048,'coding':8192}


def check_authorization(auth,plan_hash):
    if auth['protocol']!='controlled-final-v1' or auth['plan_sha256']!=plan_hash:
        raise ValueError('Wrong final-study authorization')
    cap,total=D(auth['ceiling_usd']),D(auth['overall_ceiling_usd'])
    if not (cap.is_finite() and total.is_finite() and 0<cap<=total<=20):raise ValueError('Invalid study ceiling')
    if auth['final_runs_enabled'] is not True or not auth.get('instruction'):
        raise ValueError('Explicit final-study instruction required')
    if auth['kind'] not in {'actual-provider','fixture-provider'}:raise ValueError('Wrong evidence kind')
    if len(auth['grants'])!=64 or len(set(auth['grants']))!=64:raise ValueError('Exactly 64 one-use study grants required')
    if auth['output_limits']!=OUTPUT_LIMITS:raise ValueError('Workload output limits changed')
    if len(auth['prior_journals'])!=2:raise ValueError('Both sample journals must be retained')
    if auth['kind']=='actual-provider':
        if not auth.get('journal_id') or not Path(auth.get('journal_path','')).is_absolute():
            raise ValueError('Canonical live journal identity required')


def baseline_amounts(auth,raws=None):
    """Sum direct requests once across the initial sample and its amendment."""
    refs=auth['prior_journals']
    raws=raws if raws is not None else [Path(r['path']).read_bytes() for r in refs]
    if len(raws)!=2:raise ValueError('Incomplete sample history')
    documents=[];amounts=[];requests=set();grants=set()
    for ref,raw in zip(refs,raws):
        if hashlib.sha256(raw).hexdigest()!=ref['sha256']:raise ValueError('Prior journal changed')
        data=json.loads(raw);earlier=data['authorization']
        if earlier['protocol']!='controlled-live-smoke-v1' or earlier['kind']!=auth['kind']:
            raise ValueError('Prior evidence is not the matching live sample')
        if any(t['status']=='open' for t in data['native_tasks']):raise ValueError('Prior task still open')
        if grants&set(earlier['grants']) or set(auth['grants'])&set(earlier['grants']):
            raise ValueError('Never reuse a sample grant')
        grants.update(earlier['grants'])
        known=D(0);held=D(0)
        for r in data['requests']:
            if r['id'] in requests:raise ValueError('Duplicate predecessor request')
            requests.add(r['id']);reserve=D(r['reserved_usd'])
            if not reserve.is_finite() or reserve<=0:raise ValueError('Invalid predecessor reservation')
            if r['settled_usd'] is None:held+=reserve
            else:
                cost=D(r['settled_usd'])
                if not cost.is_finite() or not 0<=cost<=reserve:raise ValueError('Invalid predecessor charge')
                known+=cost
        documents.append(data);amounts.append((known,held))
    first,second=documents
    if not first.get('halted') or 'parent_journal' in first['authorization']:
        raise ValueError('Initial halted sample required')
    parent=second['authorization']['parent_journal']
    if parent['sha256']!=refs[0]['sha256'] or (D(parent['known_usd']),D(parent['held_usd']))!=amounts[0]:
        raise ValueError('Sample amendment does not retain the initial sample')
    if (second.get('halted') or any(t['status']!='finished' for t in second['native_tasks'])
        or [t['id'] for t in second['native_tasks']]!=['controlled:'+g for g in second['authorization']['grants']]):
        raise ValueError('Corrected sample must be complete')
    known=sum((a[0] for a in amounts),D(0));held=sum((a[1] for a in amounts),D(0))
    if (known,held)!=(D(auth['baseline_known_usd']),D(auth['baseline_held_usd'])):
        raise ValueError('Sample totals differ from authorization')
    if known+held>=D(auth['ceiling_usd']):raise ValueError('No study headroom')
    return known,held


class StudyBudget(SmokeBudget):
    """Reuse durable ordering/reservation controls through explicit scope hooks."""
    validate_authorization=staticmethod(check_authorization)
    baseline_amounts=staticmethod(baseline_amounts)

    def valid_output_limit(self,limit):return limit==OUTPUT_LIMITS[self.control['row']['workload']]


def initialize_journal(path,auth):
    check_authorization(auth,auth['plan_sha256']);baseline_amounts(auth)
    initialize_live_journal(path,auth,validate=check_authorization)


class StudyAudit(ControlledAuditProtocol):
    def __init__(self,kind):self.evidence_kind=kind

    def validate_authorization(self,config,journal):
        auth=journal['authorization'];control=config['controlled']
        check_authorization(auth,control['plan_sha256'])
        assert auth==json.loads((self.folder/'study-authorization.json').read_text())
        assert digest(auth)==config['funding_sha256'] and auth['kind']==config['kind']
        assert auth['source_sha256']==digest(config['source_sha256'])
        # Independently recompute the inherited baseline from archived journals.
        earlier=[];amounts=[];seen=set();prior_grants=set()
        for i,ref in enumerate(auth['prior_journals']):
            raw=(self.folder/f'prior-budget-{i}.json').read_bytes()
            assert hashlib.sha256(raw).hexdigest()==ref['sha256']
            data=json.loads(raw);a=data['authorization']
            assert a['protocol']=='controlled-live-smoke-v1' and a['kind']==config['kind']
            assert all(t['status']!='open' for t in data['native_tasks'])
            assert not prior_grants&set(a['grants']) and not set(auth['grants'])&set(a['grants'])
            prior_grants.update(a['grants']);known=D(0);held=D(0)
            for r in data['requests']:
                assert r['id'] not in seen;seen.add(r['id'])
                reserve=D(r['reserved_usd']);assert reserve.is_finite() and reserve>0
                if r['settled_usd'] is None:held+=reserve
                else:
                    cost=D(r['settled_usd']);assert cost.is_finite() and 0<=cost<=reserve
                    known+=cost
            earlier.append(data);amounts.append((known,held))
        assert earlier[0]['halted'] and 'parent_journal' not in earlier[0]['authorization']
        parent=earlier[1]['authorization']['parent_journal']
        assert parent['sha256']==auth['prior_journals'][0]['sha256']
        assert (D(parent['known_usd']),D(parent['held_usd']))==amounts[0]
        assert not earlier[1].get('halted')
        assert all(t['status']=='finished' for t in earlier[1]['native_tasks'])
        assert [t['id'] for t in earlier[1]['native_tasks']]==['controlled:'+g for g in earlier[1]['authorization']['grants']]
        known=sum((a[0] for a in amounts),D(0));held=sum((a[1] for a in amounts),D(0))
        assert (known,held)==(D(auth['baseline_known_usd']),D(auth['baseline_held_usd']))
        plan=json.loads((self.folder/'controlled-plan.json').read_text())
        assert auth['grants']==[r['attempt'] for r in plan['schedule']]
        if config['kind']=='actual-provider':assert journal['journal_id']==auth['journal_id']
        tasks=journal['native_tasks'];ids=[t['id'] for t in tasks]
        assert ids==['controlled:'+g for g in auth['grants'][:len(tasks)]]
        assert ids and ids[-1]==config['task_id'] and all(t['status']=='finished' for t in tasks[:-1])
        rows={r['attempt']:r for r in plan['schedule']}
        for t in tasks:
            assert t['id']=='controlled:'+t['control']['row']['attempt']
            assert t['control']['row']==rows[t['control']['row']['attempt']]
            assert t['control']['plan_sha256']==auth['plan_sha256']
            assert t['evidence_kind']==auth['kind'] and t['source_sha256']==auth['source_sha256']
            assert t['model']==t['control']['row']['model'] and t['status'] in {'finished','failed'}
        assert len({r['id'] for r in journal['requests']})==len(journal['requests'])
        assert all(r['task_id'] in ids for r in journal['requests'])
        assert [ids.index(r['task_id']) for r in journal['requests']]==sorted(ids.index(r['task_id']) for r in journal['requests'])
        by_id={t['id']:t for t in tasks};spent=known+held
        for index,r in enumerate(journal['requests']):
            task=by_id[r['task_id']];workload=task['control']['row']['workload']
            limit={'summary':2048,'coding':8192}[workload]
            assert r['model']==task['model'] and r['max_input_tokens']==200000 and r['max_output_tokens']==limit
            assert type(r['body_bytes']) is int and 0<r['body_bytes']<=90000
            rate={'claude-sonnet-5-5':D(4),'gpt-6.2-sol':D(5)}[r['model']]
            reserve=(D(200000)*rate+D(limit)*10)/1000000
            assert D(r['reserved_usd'])==reserve and spent+reserve<=D(auth['ceiling_usd'])
            assert sum(x['task_id']==r['task_id'] for x in journal['requests'])<=32
            if r['settled_usd'] is None:assert index==len(journal['requests'])-1
            else:
                cost=D(r['settled_usd']);assert cost.is_finite() and 0<=cost<=reserve
                spent+=cost

    def task(self,config,journal):
        matches=[t for t in journal['native_tasks'] if t['id']==config['task_id']]
        assert len(matches)==1
        return matches[0]

    def validate_journal(self,config,journal,folder):
        self.folder=folder
        super().validate_journal(config,journal,folder)

    def extra_result(self,folder,config,packets):
        result=super().extra_result(folder,config,packets)
        result.update(synthetic_usage=config['kind']=='fixture-provider',
            external_provider_requests=len(packets) if config['kind']=='actual-provider' else 0,
            purpose='controlled-final-comparison')
        return result


def audit(folder):
    config=json.loads((Path(folder)/'configuration.json').read_text())
    return reconstruct(folder,StudyAudit(config['kind']))


class StudyProfile(ControlledProfile):
    def __init__(self,plan,row,auth,journal,live):
        super().__init__(plan,row)
        self.auth=clone(auth);self.journal=Path(journal);self.live=live
        check_authorization(auth,self.control['plan_sha256']);baseline_amounts(auth)
        check_journal_path(journal,auth)
        if auth['kind']!=('actual-provider' if live else 'fixture-provider'):raise ValueError('Evidence kind mismatch')
        if auth['grants']!=[r['attempt'] for r in self.plan['schedule']]:raise ValueError('Frozen order differs from grants')
        if auth['source_sha256']!=digest(hashes()):raise ValueError('Authorized source changed')

    def check(self,live,replacement):
        if live!=self.live or replacement:raise ValueError('Wrong final-study invocation')

    def budget(self,out,live):
        (out/'controlled-plan.json').write_bytes(self.raw_plan)
        save(out/'study-authorization.json',self.auth)
        for i,ref in enumerate(self.auth['prior_journals']):
            (out/f'prior-budget-{i}.json').write_bytes(Path(ref['path']).read_bytes())
        self.ledger=StudyBudget(self.journal,self.auth,self.control)
        return self.ledger

    def config(self):return {**super().config(),'funding_sha256':digest(self.auth)}
    def sender(self,p,scenario,live):return None if live else super().sender(p,scenario,False)
    def audit(self,out):return audit(out)


def audit_study(folders,journal):
    """Cover every final-ledger request with a packet audit; no silent omissions."""
    folders=[Path(f) for f in folders];assert folders
    data=json.loads(Path(journal).read_text());auth=data['authorization']
    raws=[(folders[0]/f'prior-budget-{i}.json').read_bytes() for i in range(2)]
    known,held=baseline_amounts(auth,raws)
    ids=[t['id'] for t in data['native_tasks']]
    assert ids==['controlled:'+g for g in auth['grants'][:len(ids)]]
    assert not any(r['settled_usd'] is None for r in data['requests'])
    if auth['kind']=='actual-provider':assert data['journal_id']==auth['journal_id']
    seen=set();reports=[];total=D(0)
    for folder in folders:
        result=audit(folder);identity=result['task_id']
        assert identity not in seen;seen.add(identity)
        saved=json.loads((folder/'budget-journal.json').read_text())
        assert saved['authorization']==auth
        assert saved['requests']==data['requests'][:len(saved['requests'])]
        assert saved['native_tasks']==data['native_tasks'][:len(saved['native_tasks'])]
        if auth['kind']=='actual-provider':assert saved['journal_id']==data['journal_id']
        current=[r for r in data['requests'] if r['task_id']==identity]
        assert current==[r for r in saved['requests'] if r['task_id']==identity]
        if identity==ids[-1]:assert saved['requests']==data['requests'] and saved['native_tasks']==data['native_tasks']
        assert D(result['estimated_usd'])==sum((D(r['settled_usd']) for r in current),D(0))
        total+=D(result['estimated_usd']);reports.append(result)
    assert seen==set(ids) and all(r['task_id'] in seen for r in data['requests'])
    assert total==sum((D(r['settled_usd']) for r in data['requests']),D(0))
    assert total+known+held<=D(auth['ceiling_usd'])
    complete=len(ids)==64 and all(t['status']=='finished' for t in data['native_tasks'])
    return {'kind':auth['kind'],'tasks':len(ids),'all_grants_consumed':len(ids)==64,
        'estimated_usd':str(total),'combined_known_estimated_usd':str(total+known),
        'retained_sample_reservation_usd':str(held),'study_accounting_complete':True,
        'combined_accounting_complete':held==0,'all_tasks_correct':all(r['workflow_complete'] and r['client_returncode']==0 for r in reports),
        'all_cache_policies_valid':all(r['condition_valid'] for r in reports),
        'realized_study_balance_claimed':complete and all(r['condition_valid'] for r in reports),
        'model_request_attempts':len(data['requests']),'results':reports}


def run(plan_path,authorization,journal,out,*,live=False,max_tasks=None,resume=False):
    plan_path=Path(plan_path);plan=json.loads(plan_path.read_text());validate_plan(plan)
    auth=json.loads(Path(authorization).read_text())
    check_authorization(auth,hashlib.sha256(plan_path.read_bytes()).hexdigest());baseline_amounts(auth)
    if auth['grants']!=[r['attempt'] for r in plan['schedule']]:raise ValueError('Frozen study order differs')
    if auth['kind']!=('actual-provider' if live else 'fixture-provider'):raise ValueError('Live execution needs its own authorization')
    if max_tasks is not None and (type(max_tasks) is not int or max_tasks<=0):raise ValueError('Invalid checkpoint')
    selected=remaining_grants(auth,journal,resume)[:max_tasks]
    if not selected:raise ValueError('No unused final-study grants')
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    rows={r['attempt']:r for r in plan['schedule']};results=[]
    for attempt in selected:
        row=rows[attempt];folder=out/attempt
        profile=StudyProfile(plan_path,row,auth,journal,live)
        try:
            result=workflow(row['provider'],row['workload'],row['mode'],folder,live=live,profile=profile)
            results.append({'attempt':attempt,'packet':str(folder),'cache_policy':row['cache_policy'],
                **result,'cache_observation':cache_observation(result)})
            save(out/'progress.json',{'kind':'live-controlled-study' if live else 'prepared-controlled-study',
                'results':results,'budget':profile.ledger.export()})
            if not (result['workflow_complete'] and result['condition_valid'] and result['accounting_complete'] and result['client_returncode']==0):
                profile.ledger.halt('Incorrect output, invalid condition or incomplete accounting')
                save(out/'stopped.json',{'reason':'Retain failed attempt; no automatic replacement','attempt':attempt})
                break
        except Exception as error:
            save(out/'stopped.json',{'reason':'Retain attempt; no automatic replacement','error_type':type(error).__name__,'attempt':attempt})
            if hasattr(profile,'ledger'):
                profile.ledger.halt('Workflow or evidence failure')
                save(out/'budget-after-stop.json',profile.ledger.export())
            raise
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan',type=Path,required=True);parser.add_argument('--authorization',type=Path,required=True)
    parser.add_argument('--journal',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--live',action='store_true');parser.add_argument('--resume',action='store_true')
    parser.add_argument('--max-tasks',type=int)
    args=parser.parse_args()
    run(args.plan,args.authorization,args.journal,args.out,live=args.live,max_tasks=args.max_tasks,resume=args.resume)


if __name__=='__main__':main()
