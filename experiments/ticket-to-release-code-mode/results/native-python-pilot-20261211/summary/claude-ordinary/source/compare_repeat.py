"""Reconstruct both coding rounds and original-task regression without API access."""
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from statistics import median

from live_audit import audit,lines
from compare_four import CASES as FIRST

ROOT=Path(__file__).resolve().parent
RESULT=ROOT/'results/live-20261210-repeat'


def read(path):return json.loads(path.read_text())


def metrics(folder):
    result=audit(folder);execution=read(folder/'execution.json');config=read(folder/'configuration.json')
    result.update(client_elapsed_seconds=execution['client_elapsed_ms']/1000,
        preflight_seconds=execution.get('token_preflight_elapsed_ms',0)/1000,
        elapsed_excluding_count_waits_seconds=execution.get('client_elapsed_excluding_preflight_ms',execution['client_elapsed_ms'])/1000,
        model_options=config['model_options'],total_tokens=sum(result['usage'].values()),
        agent_tool_calls=sum(e['event']=='dispatch' for e in lines(folder/'client-events.jsonl')))
    if config.get('workload','coding')=='coding':
        v=read(folder/'external-verification.json');checks=[c for r in v['results'] for c in r['checks']]
        result.update(acceptance_cases=len(checks),acceptance_cases_passed=sum(c['passed'] for c in checks))
    return result


def reduction(ordinary,code):
    return str((Decimal(ordinary)-Decimal(code))/Decimal(ordinary)*100)


def compare():
    rounds={};summary={};round1={};round2={}
    for client in ['python','spring-ai']:
        for mode in ['ordinary','code']:
            key=client+'-'+mode;one=FIRST[key];two=RESULT/('coding-'+key);small=RESULT/('summary-'+key)
            round1[key]=metrics(one);round2[key]=metrics(two);summary[key]=metrics(small)
            a,b=read(one/'configuration.json'),read(two/'configuration.json')
            assert a['task']==b['task'] and a['model_options']==b['model_options']
            assert sorted(a['tool_definitions'],key=lambda t:t['name'])==sorted(b['tool_definitions'],key=lambda t:t['name'])
            assert read(one/'initial-files.json')==read(two/'initial-files.json')
    for label,runs in [('first',round1),('repeat',round2)]:
        rounds[label]={client:{'ordinary_usd':runs[client+'-ordinary']['estimated_usd'],
            'code_usd':runs[client+'-code']['estimated_usd'],
            'code_cost_reduction_percent':reduction(runs[client+'-ordinary']['estimated_usd'],runs[client+'-code']['estimated_usd'])}
            for client in ['python','spring-ai']}
    averages={}
    for client in ['python','spring-ai']:
        values={mode:[Decimal(r[client+'-'+mode]['estimated_usd']) for r in [round1,round2]] for mode in ['ordinary','code']}
        means={m:sum(v)/2 for m,v in values.items()}
        averages[client]={'n_per_mode':2,'ordinary_mean_usd':str(means['ordinary']),'code_mean_usd':str(means['code']),
            'code_cost_reduction_percent':reduction(means['ordinary'],means['code']),
            'ordinary_range_usd':[str(min(values['ordinary'])),str(max(values['ordinary']))],
            'code_range_usd':[str(min(values['code'])),str(max(values['code']))]}
    review=read(RESULT/'summary-content-review.json')
    reviews={r['task']:r for r in review['drafts']}
    for key,result in summary.items():
        r=reviews['live-round2-summary-'+key]
        assert r['draft_sha256']==hashlib.sha256(result['draft'].encode()).hexdigest() and r['reference_consistent'] is True
    original=ROOT.parent/'code-mode-tool-permissions/results/live-20261210/comparison'
    old_tasks=read(original/'results.json')['tasks'];old_clean=[]
    for client in ['python','spring-ai']:
        for mode in ['ordinary','code']:
            selected=[r for r in old_tasks if r['case']=='clean' and r['client']==client and r['mode']==mode]
            assert len(selected)==3
            costs=[]
            for row in selected:
                packet=original/'tasks'/row['task_id'];usage=[x['response']['usage'] for x in lines(packet/'provider.jsonl')]
                cost=sum(((Decimal(u['input_tokens'])*2+Decimal(u['output_tokens'])*10)/1000000 for u in usage),Decimal(0))
                assert cost==Decimal(row['estimated_usd']);costs.append(str(cost))
                assert read(packet/'state.json')['documents']==read(RESULT/('summary-'+client+'-'+mode)/'initial-files.json')
            old_clean.append({'client':client,'mode':mode,'n':3,'costs_usd':costs,
                'mean_usd':str(sum(map(Decimal,costs))/3),'median_recorded_seconds':median(r['end_to_end_ms']/1000 for r in selected),
                'tasks':[r['task_id'] for r in selected]})
    assert old_clean==read(RESULT/'old-clean-baseline.json')
    schedule=read(RESULT/'schedule.json')['schedule'];last=RESULT/('-'.join(schedule[-1]))
    ledger=read(last/'budget-journal.json');grants=[g for g in ledger['task_authorizations'] if g['task'].startswith('round2-')]
    assert len(grants)==8 and {g['baseline_usd'] for g in grants}=={'1.297684'}
    assert {g['additional_ceiling_usd'] for g in grants}=={'2.58'}
    coding_cost=sum((Decimal(r['estimated_usd']) for r in round2.values()),Decimal(0))
    summary_cost=sum((Decimal(r['estimated_usd']) for r in summary.values()),Decimal(0));new=coding_cost+summary_cost
    assert new<=Decimal('2.58') and Decimal(ledger['settled_usd'])==Decimal('1.297684')+new and not ledger['pending_reservations']
    assert all(r['accounting_complete'] and r['workflow_complete'] for r in list(round1.values())+list(round2.values())+list(summary.values()))
    return {'coding_first':round1,'coding_repeat':round2,'coding_pairs':rounds,'coding_two_run_averages':averages,'old_clean_baseline':old_clean,
        'original_task_current_code':summary,'summary_code_cost_increase_percent':{
            client:str((Decimal(summary[client+'-code']['estimated_usd'])/Decimal(summary[client+'-ordinary']['estimated_usd'])-1)*100)
            for client in ['python','spring-ai']},
        'all_eight_new_tasks_complete':True,'scope':'Two coding runs per condition, one current-code clean-summary run per condition',
        'accounting':{'new_coding_usd':str(coding_cost),'new_summary_usd':str(summary_cost),'new_total_usd':str(new),
            'allowance_usd':'2.58','remaining_usd':str(Decimal('2.58')-new),'all_task_attempts_settled_usd':ledger['settled_usd'],
            'all_task_attempts_requests':len(ledger['requests']),'new_generation_requests':sum(r['model_requests'] for r in list(round2.values())+list(summary.values())),
            'pending_reservations':0},
        'timing_note':'Repeat raw elapsed includes free token-count HTTP waits; adjusted elapsed subtracts only recorded count waits. Costs use generation usage only.'}


if __name__=='__main__':print(json.dumps(compare(),indent=2))
