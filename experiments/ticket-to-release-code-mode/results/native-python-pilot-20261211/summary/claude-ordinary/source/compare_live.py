"""Recompute the saved one-task comparison without contacting a model provider."""
import json
from decimal import Decimal
from pathlib import Path

from live_audit import audit, lines

ROOT=Path(__file__).resolve().parent
CASES={'ordinary':ROOT/'results/live-20261210-replacement/python-ordinary',
       'code':ROOT/'results/live-20261210-pilot/python-code'}


def metrics(folder):
    result=audit(folder)
    execution=json.loads((folder/'execution.json').read_text())
    verification=json.loads((folder/'external-verification.json').read_text())
    checks=[c for verifier in verification['results'] for c in verifier['checks']]
    events=lines(folder/'client-events.jsonl')
    return {**result,'total_tokens':sum(result['usage'].values()),
            'client_elapsed_seconds':execution['client_elapsed_ms']/1000,
            'end_to_end_seconds':execution['total_elapsed_ms']/1000,
            'agent_tool_calls':sum(e['event']=='dispatch' for e in events),
            'acceptance_cases':len(checks),'acceptance_cases_passed':sum(c['passed'] for c in checks)}


def compare():
    rows={name:metrics(folder) for name,folder in CASES.items()}
    configs={name:json.loads((p/'configuration.json').read_text()) for name,p in CASES.items()}
    ordinary,code=configs['ordinary'],configs['code']
    assert ordinary['model_options']==code['model_options']
    assert ordinary['task']==code['task'] and ordinary['client']==code['client']=='python'
    assert ordinary['approval_policy']==code['approval_policy']=='withheld'
    assert json.loads((CASES['ordinary']/'initial-files.json').read_text())==json.loads((CASES['code']/'initial-files.json').read_text())
    stable=[name for name in code['source_sha256'] if name.startswith(('app/','clients/','fixtures/','verification/'))
            or name in {'python_client.py','server.py','worker.js','runtime_supervisor.py','live_gateway.py'}]
    assert all(ordinary['source_sha256'].get(n)==code['source_sha256'][n] for n in stable)
    changed=sorted(n for n in set(ordinary['source_sha256'])|set(code['source_sha256'])
                   if ordinary['source_sha256'].get(n)!=code['source_sha256'].get(n))
    assert set(changed)<={'live_budget.py','live_study.py','live_audit.py','tests/test_live.py'}
    ledger=json.loads((CASES['ordinary']/'budget-journal.json').read_text())
    grant=next(g for g in ledger['task_authorizations'] if g['task']==ordinary['task_id'])
    replacement=Decimal(rows['ordinary']['estimated_usd'])
    assert grant['additional_ceiling_usd']=='3.59' and replacement<=Decimal('3.59')
    assert grant['baseline_usd']=='0.288816'
    failure=metrics(ROOT/'results/live-20261210-pilot/python-ordinary')
    total=replacement+Decimal(rows['code']['estimated_usd'])+Decimal(failure['estimated_usd'])
    assert total==Decimal(ledger['settled_usd']) and ledger['pending_reservations']==0
    def reduction(a,b):return str((Decimal(str(a))-Decimal(str(b)))/Decimal(str(a))*100)
    return {'scope':'One successful Python task per mode; all retries within each attempt are included',
            'model_options':ordinary['model_options'],'matched_application_files':len(stable),
            'different_source_files':changed,'successful_pair':all(x['workflow_complete'] for x in rows.values()),
            'modes':rows,'code_mode_reduction_percent':{
                'usage_cost':reduction(rows['ordinary']['estimated_usd'],rows['code']['estimated_usd']),
                'total_tokens':reduction(rows['ordinary']['total_tokens'],rows['code']['total_tokens']),
                'client_elapsed_seconds':reduction(rows['ordinary']['client_elapsed_seconds'],rows['code']['client_elapsed_seconds'])},
            'accounting':{'replacement_allowance_usd':'3.59','replacement_usage_usd':str(replacement),
                'remaining_from_replacement_allowance_usd':str(Decimal('3.59')-replacement),
                'successful_pair_usage_usd':str(replacement+Decimal(rows['code']['estimated_usd'])),
                'earlier_failed_ordinary_usage_usd':failure['estimated_usd'],
                'all_attempts_usage_usd':str(total),'original_ceiling_usd':'3.88',
                'remaining_under_original_ceiling_usd':str(Decimal('3.88')-total),'pending_reservations':0}}


if __name__=='__main__':print(json.dumps(compare(),indent=2))
