"""Small opt-in live validation, with its own scope and shared durable ceiling."""
from audit_runtime import require_assertions
require_assertions(__debug__)

import argparse
from contextlib import contextmanager
from decimal import Decimal as D
import hashlib
import json
import os
from pathlib import Path
import uuid

from credential_smoke import PilotBudget,clone,now,CATALOG
from controlled_audit import ControlledAuditProtocol,validate_plan
from controlled_runner import ControlledProfile
from native_audit import audit as reconstruct
from native_budget import MAX_BODY,MAX_INPUT,MAX_REQUESTS,reservation_input_rate
from native_pilot import workflow
from reproduce import hashes
from transport import save


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def check_authorization(auth,plan_hash):
    if auth['protocol']!='controlled-live-smoke-v1' or auth['plan_sha256']!=plan_hash:
        raise ValueError('Wrong smoke funding scope')
    cap,total=D(auth['ceiling_usd']),D(auth['overall_ceiling_usd'])
    if not (cap.is_finite() and total.is_finite() and 0<cap<=3 and cap<=total<=20):raise ValueError('Invalid allowance')
    if cap>2 and 'parent_journal' not in auth:raise ValueError('Expanded diagnostic allowance must retain previous spending and holds')
    if auth['final_runs_enabled'] is not False:raise ValueError('Final study is not enabled')
    if auth['kind'] not in {'actual-provider','fixture-provider'}:raise ValueError('Unknown evidence kind')
    if auth['kind']=='actual-provider':
        if not isinstance(auth.get('journal_id'),str) or not auth['journal_id']:
            raise ValueError('Missing durable journal identity')
        if not Path(auth.get('journal_path','')).is_absolute():raise ValueError('Missing canonical live journal path')
    if not auth['grants'] or len(auth['grants'])>12 or len(auth['grants'])!=len(set(auth['grants'])):
        raise ValueError('Invalid one-use grants')


def parent_amounts(auth,raw=None):
    """Carry a halted predecessor's full charges and unresolved reservations."""
    if 'parent_journal' not in auth:return D(0),D(0)
    parent=auth['parent_journal']
    if raw is None:raw=Path(parent['path']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=parent['sha256']:raise ValueError('Predecessor journal changed')
    data=json.loads(raw)
    if 'parent_journal' in data['authorization']:raise ValueError('Nested diagnostic amendments are not enabled')
    if auth['kind']=='actual-provider' and data['authorization'].get('kind')!='actual-provider':
        raise ValueError('Actual spending cannot inherit fixture evidence')
    if not data.get('halted') or any(t['status']=='open' for t in data['native_tasks']):
        raise ValueError('Predecessor must be halted with all tasks settled operationally')
    if set(auth['grants'])&set(data['authorization']['grants']):raise ValueError('Never reuse predecessor grants')
    known=D(0);held=D(0)
    for row in data['requests']:
        reserve=D(row['reserved_usd'])
        if not reserve.is_finite() or reserve<=0:raise ValueError('Invalid predecessor reservation')
        if row['settled_usd'] is None:held+=reserve
        else:
            value=D(row['settled_usd'])
            if not value.is_finite() or not 0<=value<=reserve:raise ValueError('Invalid predecessor charge')
            known+=value
    if known!=D(parent['known_usd']) or held!=D(parent['held_usd']):raise ValueError('Predecessor totals differ')
    if known+held>=D(auth['ceiling_usd']):raise ValueError('No diagnostic headroom')
    return known,held


def check_journal_path(path,auth):
    if auth['kind']=='actual-provider' and Path(path).resolve()!=Path(auth['journal_path']).resolve():
        raise ValueError('Authorization is bound to a different live journal')


def initialize_live_journal(path,auth,*,validate=check_authorization):
    """Create the sole authorized ledger once; normal live execution never creates one."""
    path=Path(path);validate(auth,auth['plan_sha256']);check_journal_path(path,auth)
    if auth['kind']!='actual-provider':raise ValueError('Only an explicit live authorization can initialize this ledger')
    path.parent.mkdir(parents=True,exist_ok=True);path.parent.chmod(0o700)
    marker=path.with_name(path.name+'.created')
    fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as stream:
        json.dump({'journal_id':auth['journal_id'],'authorization_sha256':digest(auth)},stream)
        stream.flush();os.fsync(stream.fileno())
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as stream:
        json.dump({'authorization':auth,'journal_id':auth['journal_id'],'requests':[],'native_tasks':[]},stream,indent=2)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())


class SmokeBudget(PilotBudget):
    """One sample scope, no reuse of previous pilot journals or task identities."""
    validate_authorization=staticmethod(check_authorization)
    baseline_amounts=staticmethod(parent_amounts)

    def valid_output_limit(self,limit):return 0<limit<=2048

    def validate_amounts(self,data,baseline):
        rows=data.get('requests',[]);total=sum(baseline,D(0));seen=set()
        for row in rows:
            if row['id'] in seen:raise ValueError('Duplicate budget request')
            seen.add(row['id']);reserve=D(row['reserved_usd'])
            if not reserve.is_finite() or reserve<=0:raise ValueError('Invalid current reservation')
            cost=reserve if row['settled_usd'] is None else D(row['settled_usd'])
            if not cost.is_finite() or not 0<=cost<=reserve:raise ValueError('Invalid current settlement')
            total+=cost
        if total>self.cap:raise ValueError('Current spending and holds exceed the shared ceiling')

    def __init__(self,path,auth,control):
        self.path=Path(path);self.authorization=clone(auth);self.control=clone(control)
        self.validate_authorization(auth,control['plan_sha256'])
        check_journal_path(self.path,auth)
        if auth['kind']=='actual-provider' and not self.path.is_file():raise ValueError('Preinitialized live journal required')
        self.cap=D(auth['ceiling_usd'])
        if self.path.is_symlink() or self.path.with_name(self.path.name+'.lock').is_symlink():
            raise ValueError('Budget cannot be a symlink')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.transaction() as data:
            if not data:data.update(authorization=self.authorization,requests=[],native_tasks=[])

    @contextmanager
    def transaction(self):
        with super().transaction() as data:
            baseline=self.baseline_amounts(self.authorization)
            if self.authorization['kind']=='actual-provider':
                marker=self.path.with_name(self.path.name+'.created')
                if marker.is_symlink() or not marker.is_file() or json.loads(marker.read_text())!={'journal_id':self.authorization['journal_id'],'authorization_sha256':digest(self.authorization)}:
                    raise ValueError('Live journal initialization marker is missing or changed')
                if data.get('journal_id')!=self.authorization['journal_id']:
                    raise ValueError('Live journal is missing or has been replaced')
            if data and data.get('authorization')!=self.authorization:raise ValueError('Funding changed')
            self.validate_amounts(data,baseline)
            yield data
            self.validate_amounts(data,baseline)

    def open_task(self,identity,provider,source_hash,kind,evidence_kind):
        row=self.control['row']
        if (identity!='controlled:'+row['attempt'] or row['attempt'] not in self.authorization['grants']
            or provider.model!=row['model'] or provider.name.lower()!=row['provider'] or kind!='workflow'
            or evidence_kind!=self.authorization['kind'] or source_hash!=self.authorization['source_sha256']):
            raise ValueError('Task outside authorized smoke scope')
        with self.transaction() as data:
            if data.get('halted'):raise ValueError('Sample halted; no automatic resume')
            if any(t['status']!='finished' for t in data['native_tasks']):raise ValueError('A prior task did not finish successfully')
            if any(r['settled_usd'] is None for r in data['requests']):raise ValueError('Unresolved usage')
            index=len(data['native_tasks'])
            if index>=len(self.authorization['grants']) or row['attempt']!=self.authorization['grants'][index]:
                raise ValueError('Follow the frozen smoke order')
            if any(t['id']==identity or t['status']=='open' for t in data['native_tasks']):
                raise ValueError('Consumed identity or unsettled task')
            data['native_tasks'].append({'id':identity,'model':provider.model,'kind':kind,'evidence_kind':evidence_kind,
                'source_sha256':source_hash,'status':'open','opened_at':now(),'control':self.control})

    def reserve_native(self,task,provider,body,limit):
        if self.authorization['kind']=='actual-provider' and digest(hashes())!=self.authorization['source_sha256']:
            raise ValueError('Source changed before provider request')
        raw=json.dumps(body,separators=(',',':')).encode()
        if len(raw)>MAX_BODY or type(limit) is not int or not self.valid_output_limit(limit):raise ValueError('Outside authorized request bounds')
        reserve=(D(MAX_INPUT)*reservation_input_rate(provider)+D(limit)*provider.output_rate)/1000000
        with self.transaction() as data:
            if data.get('halted'):raise ValueError('Sample halted')
            tasks=[t for t in data['native_tasks'] if t['id']==task]
            if len(tasks)!=1 or tasks[0]['status']!='open' or tasks[0]['model']!=provider.model:
                raise ValueError('Task not open for this model')
            if any(r['settled_usd'] is None for r in data['requests']):raise ValueError('Unresolved usage')
            if sum(r['task_id']==task for r in data['requests'])>=MAX_REQUESTS:raise ValueError('Request limit')
            known,held=self.baseline_amounts(self.authorization)
            spent=known+held+sum((D(r['settled_usd']) for r in data['requests']),D(0))
            if spent+reserve>self.cap:raise ValueError('Shared sample ceiling would be exceeded')
            identity=task+':'+uuid.uuid4().hex
            data['requests'].append({'id':identity,'task_id':task,'kind':'workflow','model':provider.model,
                'reserved_usd':str(reserve),'settled_usd':None,'request_sha256':hashlib.sha256(raw).hexdigest(),
                'opened_at':now(),'max_input_tokens':MAX_INPUT,'max_output_tokens':limit,'body_bytes':len(raw)})
            return identity,raw

    def close_task(self,task,status):
        if status not in {'finished','failed'}:raise ValueError('Invalid task state')
        with self.transaction() as data:
            current=next(t for t in data['native_tasks'] if t['id']==task)
            if current['status']!='open':raise ValueError('Task already closed')
            current.update(status=status,closed_at=now())

    def export(self):
        with self.transaction() as data:return clone(data)

    def halt(self,reason):
        with self.transaction() as data:data.update(halted=True,halt_reason=reason)


class SmokeAudit(ControlledAuditProtocol):
    def __init__(self,kind):self.evidence_kind=kind

    def validate_authorization(self,config,journal):
        auth=journal['authorization'];control=config['controlled']
        check_authorization(auth,control['plan_sha256'])
        assert auth==json.loads((self.folder/'smoke-authorization.json').read_text())
        assert digest(auth)==config['funding_sha256'] and auth['kind']==config['kind']
        assert auth['source_sha256']==digest(config['source_sha256'])
        baseline_known=D(0);baseline_held=D(0)
        if 'parent_journal' in auth:
            raw=(self.folder/'parent-budget-journal.json').read_bytes();parent=auth['parent_journal']
            assert hashlib.sha256(raw).hexdigest()==parent['sha256']
            earlier=json.loads(raw);assert earlier['halted'] and all(t['status']!='open' for t in earlier['native_tasks'])
            assert 'parent_journal' not in earlier['authorization']
            if config['kind']=='actual-provider':assert earlier['authorization']['kind']=='actual-provider'
            assert not set(auth['grants'])&set(earlier['authorization']['grants'])
            for row in earlier['requests']:
                reserve=D(row['reserved_usd']);assert reserve.is_finite() and reserve>0
                if row['settled_usd'] is None:baseline_held+=reserve
                else:
                    cost=D(row['settled_usd']);assert cost.is_finite() and 0<=cost<=reserve
                    baseline_known+=cost
            assert baseline_known==D(parent['known_usd']) and baseline_held==D(parent['held_usd'])
        if config['kind']=='actual-provider':assert journal['journal_id']==auth['journal_id']
        assert control['row']['attempt'] in auth['grants']
        plan=json.loads((self.folder/'controlled-plan.json').read_text())
        assert auth['grants']==plan['smoke_attempts']
        assert plan['purpose']=='cache-smoke-not-final-study'
        assert plan['final_study_execution_enabled'] is False
        tasks=journal['native_tasks'];ids=[t['id'] for t in tasks]
        assert ids==['controlled:'+g for g in auth['grants'][:len(tasks)]]
        assert ids and ids[-1]==config['task_id']
        assert all(t['status']=='finished' for t in tasks[:-1])
        plan_rows={r['attempt']:r for r in plan['schedule']}
        for t in tasks:
            assert t['id']=='controlled:'+t['control']['row']['attempt']
            assert t['control']['row']['attempt'] in auth['grants'] and t['evidence_kind']==auth['kind']
            assert t['source_sha256']==auth['source_sha256'] and t['status'] in {'finished','failed'}
            assert t['control']['row']==plan_rows[t['control']['row']['attempt']]
            assert t['model']==t['control']['row']['model'] and t['control']['plan_sha256']==auth['plan_sha256']
        assert all(r['task_id'] in ids and 0<D(r['reserved_usd'])<=D(auth['ceiling_usd']) for r in journal['requests'])
        positions=[ids.index(r['task_id']) for r in journal['requests']]
        assert positions==sorted(positions)
        assert len({r['id'] for r in journal['requests']})==len(journal['requests'])
        spent=baseline_known+baseline_held
        models={t['id']:t['model'] for t in tasks}
        for index,r in enumerate(journal['requests']):
            assert r['model']==models[r['task_id']]
            assert r['max_input_tokens']==200000 and r['max_output_tokens']==2048
            assert type(r['body_bytes']) is int and 0<r['body_bytes']<=90000
            rate={'claude-sonnet-5-5':D(4),'gpt-6.2-sol':D(5)}[r['model']]
            reserve=(D(200000)*rate+D(2048)*10)/1000000
            assert D(r['reserved_usd'])==reserve and spent+reserve<=D(auth['ceiling_usd'])
            if r['settled_usd'] is None:assert index==len(journal['requests'])-1
            else:
                cost=D(r['settled_usd'])
                assert cost.is_finite() and 0<=cost<=reserve
                spent+=cost

    def validate_journal(self,config,journal,folder):
        self.folder=folder
        super().validate_journal(config,journal,folder)

    def task(self,config,journal):
        tasks=[t for t in journal['native_tasks'] if t['id']==config['task_id']]
        assert len(tasks)==1
        return tasks[0]

    def extra_result(self,folder,config,packets):
        result=super().extra_result(folder,config,packets)
        result.update(synthetic_usage=config['kind']=='fixture-provider',
            external_provider_requests=len(packets) if config['kind']=='actual-provider' else 0,
            purpose='cache-smoke-not-final-study')
        return result


def audit(folder):
    config=json.loads((Path(folder)/'configuration.json').read_text())
    return reconstruct(folder,SmokeAudit(config['kind']))


def audit_sample(folders,journal):
    """Reconcile every task's raw packets with the single final ledger."""
    folders=list(folders);assert folders
    data=json.loads(Path(journal).read_text());totals=D(0);seen=set();reports=[]
    parent_raw=(Path(folders[0])/'parent-budget-journal.json').read_bytes() if 'parent_journal' in data['authorization'] else None
    baseline_known,baseline_held=parent_amounts(data['authorization'],parent_raw)
    ids=[t['id'] for t in data['native_tasks']]
    assert ids==['controlled:'+g for g in data['authorization']['grants'][:len(ids)]]
    assert len(ids)==len(set(ids))
    if data['authorization']['kind']=='actual-provider':assert data['journal_id']==data['authorization']['journal_id']
    assert not any(r['settled_usd'] is None for r in data['requests']),'Unresolved spending cannot pass sample audit'
    for folder in folders:
        folder=Path(folder);result=audit(folder);identity=result['task_id']
        assert identity not in seen;seen.add(identity)
        saved=json.loads((folder/'budget-journal.json').read_text())
        assert saved['authorization']==data['authorization']
        assert saved['requests']==data['requests'][:len(saved['requests'])]
        assert saved['native_tasks']==data['native_tasks'][:len(saved['native_tasks'])]
        if data['authorization']['kind']=='actual-provider':assert saved['journal_id']==data['journal_id']
        current=[r for r in data['requests'] if r['task_id']==identity]
        assert current==[r for r in saved['requests'] if r['task_id']==identity]
        if identity==ids[-1]:
            assert saved['requests']==data['requests'] and saved['native_tasks']==data['native_tasks']
        assert D(result['estimated_usd'])==sum((D(r['settled_usd']) for r in current),D(0))
        totals+=D(result['estimated_usd']);reports.append(result)
    assert seen=={t['id'] for t in data['native_tasks']}
    assert all(r['task_id'] in seen for r in data['requests'])
    assert totals==sum((D(r['settled_usd']) for r in data['requests']),D(0))
    assert totals+baseline_known+baseline_held<=D(data['authorization']['ceiling_usd'])
    return {'accounting_complete':True,'estimated_usd':str(totals),'combined_known_estimated_usd':str(totals+baseline_known),
        'retained_parent_reservation_usd':str(baseline_held),'combined_accounting_complete':baseline_held==0,'tasks':len(reports),
        'model_request_attempts':len(data['requests']),'all_tasks_correct':all(r['workflow_complete'] and r['client_returncode']==0 for r in reports),
        'all_cache_policies_valid':all(r['condition_valid'] for r in reports),'final_study_run':False}


class SmokeProfile(ControlledProfile):
    def __init__(self,plan,row,auth,journal,live):
        super().__init__(plan,row)
        self.auth=clone(auth);self.journal=Path(journal);self.live=live
        check_authorization(auth,self.control['plan_sha256'])
        check_journal_path(journal,auth)
        if auth['kind']!=('actual-provider' if live else 'fixture-provider'):raise ValueError('Evidence kind mismatch')
        if row['attempt'] not in auth['grants'] or row['workload']!='summary':raise ValueError('No grant for this task')
        if auth['source_sha256']!=digest(hashes()):raise ValueError('Frozen source differs from authorization')

    def check(self,live,replacement):
        if live!=self.live or replacement:raise ValueError('Wrong smoke invocation')

    def budget(self,out,live):
        (out/'controlled-plan.json').write_bytes(self.raw_plan)
        save(out/'smoke-authorization.json',self.auth)
        if 'parent_journal' in self.auth:
            (out/'parent-budget-journal.json').write_bytes(Path(self.auth['parent_journal']['path']).read_bytes())
        self.ledger=SmokeBudget(self.journal,self.auth,self.control)
        return self.ledger

    def config(self):return {**super().config(),'funding_sha256':digest(self.auth)}
    def sender(self,p,scenario,live):return None if live else super().sender(p,scenario,False)
    def audit(self,out):return audit(out)


def cache_observation(result):
    usage=result['usage']
    return {'reads':usage['cached'],'writes':sum(v for k,v in usage.items() if k.startswith('write_'))}


def remaining_grants(auth,journal,resume):
    journal=Path(journal)
    check_journal_path(journal,auth)
    if auth['kind']=='actual-provider' and not journal.is_file():raise ValueError('Preinitialized live journal required')
    if not journal.exists():return auth['grants']
    if journal.is_symlink():raise ValueError('Budget cannot be a symlink')
    data=json.loads(journal.read_text())
    if data['authorization']!=auth:raise ValueError('Funding changed')
    tasks=data['native_tasks']
    if not tasks:return auth['grants']
    if not resume:raise ValueError('Use explicit resume for the remaining unused smoke grants')
    if data.get('halted') or any(t['status']!='finished' for t in tasks) or any(r['settled_usd'] is None for r in data['requests']):
        raise ValueError('Failed or unresolved smoke cannot resume automatically')
    if [t['id'] for t in tasks]!=['controlled:'+a for a in auth['grants'][:len(tasks)]]:
        raise ValueError('Consumed tasks differ from frozen order')
    return auth['grants'][len(tasks):]


def run(plan_path,authorization,journal,out,*,live=False,max_tasks=None,resume=False):
    plan_path=Path(plan_path);plan=json.loads(plan_path.read_text());validate_plan(plan)
    auth=json.loads(Path(authorization).read_text());check_authorization(auth,hashlib.sha256(plan_path.read_bytes()).hexdigest())
    if auth['grants']!=plan['smoke_attempts']:raise ValueError('Frozen smoke order differs from grants')
    if live and auth['kind']!='actual-provider':raise ValueError('No live grant')
    if max_tasks is not None and (type(max_tasks) is not int or max_tasks<=0):raise ValueError('Invalid stop limit')
    selected=remaining_grants(auth,journal,resume)[:max_tasks]
    if not selected:raise ValueError('No unused smoke grant')
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    rows={r['attempt']:r for r in plan['schedule']};results=[]
    for attempt in selected:
        row=rows[attempt];folder=out/attempt
        profile=SmokeProfile(plan_path,row,auth,journal,live)
        try:
            result=workflow(row['provider'],row['workload'],row['mode'],folder,live=live,profile=profile)
            results.append({'attempt':attempt,'packet':str(folder),'cache_policy':row['cache_policy'],
                **result,'cache_observation':cache_observation(result)})
            save(out/'progress.json',{'kind':'live-smoke' if live else 'prepared-smoke','results':results,
                'final_study_run':False,'budget':profile.ledger.export()})
            if not (result['workflow_complete'] and result['condition_valid'] and result['accounting_complete'] and result['client_returncode']==0):
                profile.ledger.halt('Incorrect output, invalid cache policy or incomplete accounting')
                save(out/'stopped.json',{'reason':'Incorrect output, invalid cache policy or incomplete accounting','attempt':attempt})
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
    parser.add_argument('--live',action='store_true');parser.add_argument('--max-tasks',type=int)
    parser.add_argument('--resume',action='store_true',help='Continue unused grants after a clean deliberate stop, never retry a failure')
    args=parser.parse_args()
    run(args.plan,args.authorization,args.journal,args.out,live=args.live,max_tasks=args.max_tasks,resume=args.resume)


if __name__=='__main__':main()
