"""Prepared-response integration for the controlled protocol. No live option."""
import argparse
import hashlib
import json
from pathlib import Path

from credential_smoke import CATALOG,clone
from controlled_budget import PreparedBudget
from controlled_jobs import JOBS,PreparedCachedSender
from controlled_study import ControlledTransport,POLICIES
from controlled_audit import audit,validate_plan
from native_pilot import LegacyWorkflowProfile,workflow
from transport import save


class ControlledProfile(LegacyWorkflowProfile):
    protocol='controlled-python-v2'

    def __init__(self,plan,row,*,ceiling='5',fault=None):
        self.raw_plan=Path(plan).read_bytes();self.plan=json.loads(self.raw_plan)
        validate_plan(self.plan)
        if self.plan.get('request_policy_version',1)!=2:
            raise ValueError('Frozen request policy changed; use a newly frozen plan')
        if sum(r==row for r in self.plan['schedule'])!=1:raise ValueError('Attempt is not in the frozen schedule')
        if row['provider'] not in {'claude','openai'} or CATALOG[row['provider']].model!=row['model']:
            raise ValueError('Unverified controlled model/route')
        if row['mode'] not in {'ordinary','code'} or row['workload'] not in JOBS:raise ValueError('Invalid task')
        if POLICIES[row['cache_policy']].provider!=row['provider']:raise ValueError('Policy/provider mismatch')
        if fault not in {None,'first-cache','unpriced','wrong-window','wrong-metric'}:raise ValueError('Unknown prepared fault')
        if fault in {'wrong-window','wrong-metric'} and row['workload']!='summary':raise ValueError('Fault requires a release record')
        self.row=clone(row);self.ceiling,self.fault=ceiling,fault
        self.control={'study':self.plan['study'],'row':self.row,'plan_sha256':hashlib.sha256(self.raw_plan).hexdigest(),
            'cache_target':'within-task-reuse','fixture_fault':fault}

    def check(self,live,replacement):
        if live or replacement:raise ValueError('Controlled live execution has no budget approval or live grants')

    def job(self,workload,mode):
        if workload!=self.row['workload'] or mode!=self.row['mode']:raise ValueError('Scheduled configuration changed')
        job=JOBS[workload](self.fault)
        prompt={'task':job.task,'system':job.system,'output_limit':job.model_options['max_tokens'],
            'code_description':job.task_options.get('code_description'),'code_schema':job.task_options.get('code_schema')}
        if prompt!=self.plan['prompts'][workload]:raise ValueError('Frozen prompt profile changed')
        return job

    def budget(self,out,live):
        if live:raise ValueError('Prepared profile cannot create a live ledger')
        (out/'controlled-plan.json').write_bytes(self.raw_plan)
        self.ledger=PreparedBudget(out/'fixture-budget.json',self.control,self.ceiling)
        return self.ledger

    def identity(self,p,workload,mode,replacement):
        identity='controlled:'+self.row['attempt'];return identity,identity

    def config(self):
        return {'request_policy_version':self.plan['request_policy_version'],'approval_policy':'withheld','model':self.row['model'],'controlled':self.control,'workload_contract':JOBS[self.row['workload']].contract}

    def sender(self,p,scenario,live):
        if live:raise ValueError('A prepared sender cannot call a provider')
        return PreparedCachedSender(p,scenario,POLICIES[self.row['cache_policy']],self.fault)

    def transport(self,p,transport,out):
        def record(valid,first):
            save(transport.out/f'{transport.index:03d}'/'controlled-validation.json',
                 {'valid':valid,'first_response':first,'forwarded_to_model':valid})
        return ControlledTransport(p,POLICIES[self.row['cache_policy']],self.row['attempt'],transport,record)

    def audit(self,out):return audit(out)
    def display(self,result):
        return {k:result[k] for k in ['kind','provider','workload','mode','workload_contract',
            'condition_valid','workflow_complete','accounting_complete','external_provider_requests']}


def run_task(plan,row,out,*,ceiling='5',fault=None):
    out=Path(out).resolve()
    if out.exists():raise ValueError('Never overwrite an attempt; use a new output directory')
    profile=ControlledProfile(plan,row,ceiling=ceiling,fault=fault)
    try:
        result=workflow(row['provider'],row['workload'],row['mode'],out,profile=profile)
        status='completed' if result['workflow_complete'] else 'completed-incorrect'
        if not result['condition_valid']:status='invalid-condition'
        save(out/'attempt-status.json',{'kind':'prepared-controlled-attempt','status':status,
            'attempt':row['attempt'],'synthetic_usage':True,'external_provider_requests':0})
        return result
    except Exception as error:
        if not out.exists():out.mkdir(parents=True)
        save(out/'attempt-status.json',{'kind':'prepared-controlled-attempt','status':'harness-failed',
            'attempt':row['attempt'],'error_type':type(error).__name__,'synthetic_usage':True,
            'external_provider_requests':0,'note':'Retain this attempt; missing configuration is not a successful or free measured run.'})
        if hasattr(profile,'ledger'):save(out/'budget-journal.json',profile.ledger.export())
        import traceback
        (out/'fixture-harness-traceback.txt').write_text(traceback.format_exc())
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    select=parser.add_mutually_exclusive_group(required=True)
    select.add_argument('--attempt')
    select.add_argument('--first-round',action='store_true',help='Prepared checks for one of each configuration; not model measurements')
    parser.add_argument('--fault',choices=['first-cache','unpriced','wrong-window','wrong-metric'])
    args=parser.parse_args()
    if args.out.exists():raise ValueError('Use a new output directory')
    plan=json.loads(args.plan.read_text())
    rows=[r for r in plan['schedule'] if r['repetition']==0] if args.first_round else [r for r in plan['schedule'] if r['attempt']==args.attempt]
    if not rows or (not args.first_round and len(rows)!=1):raise ValueError('Unknown or duplicate attempt')
    if args.first_round and args.fault:raise ValueError('Inject a prepared fault into one explicit attempt')
    args.out.mkdir(parents=True)
    results=[]
    for index,row in enumerate(rows):
        folder=args.out/(row['provider']+'-'+row['workload']+'-'+row['mode']+'-'+row['cache_policy'])
        try:
            result=run_task(args.plan,row,folder,fault=args.fault)
            results.append({'case':folder.name,**result})
        except Exception:
            save(args.out/'progress.json',{'kind':'prepared-controlled-workflows','results':results,
                'stopped_at':row,'unrun':rows[index+1:],'external_provider_requests':0,'realized_study_balance_claimed':False})
            raise
        save(args.out/'progress.json',{'kind':'prepared-controlled-workflows','results':results,
            'external_provider_requests':0,'synthetic_usage':True,'realized_study_balance_claimed':False})
        if not result['condition_valid'] or not result['accounting_complete']:
            save(args.out/'stopped.json',{'reason':'Condition or accounting invalid; no automatic replacement',
                'stopped_at':row,'unrun':rows[index+1:],'external_provider_requests':0})
            break


if __name__=='__main__':main()
