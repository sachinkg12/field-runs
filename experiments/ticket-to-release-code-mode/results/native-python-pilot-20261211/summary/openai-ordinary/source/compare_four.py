"""Audit and compare the four saved coding-task runs without provider access."""
from decimal import Decimal
import base64
import json
from pathlib import Path
import re

from compare_live import metrics

ROOT=Path(__file__).resolve().parent
CASES={
    'python-ordinary':ROOT/'results/live-20261210-replacement/python-ordinary',
    'python-code':ROOT/'results/live-20261210-pilot/python-code',
    'spring-ai-ordinary':ROOT/'results/live-20261210-spring/spring-ai-ordinary',
    'spring-ai-code':ROOT/'results/live-20261210-spring/spring-ai-code'}


def previous_study(expected_model):
    folder=ROOT.parent/'code-mode-tool-permissions/results/live-20261210'
    summary=json.loads((folder/'summary.json').read_text())
    programs=[]
    profiles=set();requests=0
    for task in (folder/'comparison/tasks').iterdir():
        for line in (task/'provider.jsonl').read_text().splitlines():
            receipt=json.loads(line)
            body=json.loads(base64.b64decode(receipt['request_base64'],validate=True))
            profiles.add(json.dumps({k:body[k] for k in ['model','max_tokens','thinking','output_config','service_tier']},sort_keys=True))
            requests+=1
            for block in receipt.get('response',{}).get('content',[]):
                if block.get('type')=='tool_use' and block.get('name')=='codemode':
                    programs.append(len(re.findall(r'documents\.(?:read_document|write_draft|export_document)\s*\(',block['input']['code'])))
    assert requests==288 and len(profiles)==1
    profile=json.loads(next(iter(profiles)))
    assert profile=={'model':expected_model,'max_tokens':2048,'thinking':{'type':'adaptive','display':'omitted'},
                     'output_config':{'effort':'low'},'service_tier':'standard_only'}
    groups=[]
    for client in ['python','spring-ai']:
        ordinary=next(g for g in summary['groups'] if g['client']==client and g['mode']=='ordinary')
        code=next(g for g in summary['groups'] if g['client']==client and g['mode']=='code')
        input_difference=code['usage']['input_tokens']-ordinary['usage']['input_tokens']
        output_difference=code['usage']['output_tokens']-ordinary['usage']['output_tokens']
        groups.append({'client':client,'tasks_per_mode':ordinary['tasks'],
            'ordinary_mean_usd':ordinary['mean_estimated_usd'],'code_mean_usd':code['mean_estimated_usd'],
            'code_cost_increase_percent':str((Decimal(code['total_estimated_usd'])/Decimal(ordinary['total_estimated_usd'])-1)*100),
            'model_requests_per_task':4,'backend_operations_per_task':3,
            'input_token_difference_across18':input_difference,'output_token_difference_across18':output_difference,
            'input_cost_difference_usd':str(Decimal(input_difference)*2/1000000),
            'output_cost_difference_usd':str(Decimal(output_difference)*10/1000000)})
    return {'groups':groups,'code_programs':len(programs),'programs_with_one_literal_business_call':sum(n==1 for n in programs),
            'request_profiles_verified':requests,'earlier_model_options':profile,
            'earlier_max_output_tokens':2048,'current_max_output_tokens':8192,
            'same_model_and_effort':True,'task_and_tool_descriptions_changed':True}


def compare():
    rows={name:metrics(p) for name,p in CASES.items()}
    configs={name:json.loads((p/'configuration.json').read_text()) for name,p in CASES.items()}
    base=configs['python-ordinary']
    initial=json.loads((CASES['python-ordinary']/'initial-files.json').read_text())
    shared=[n for n in base['source_sha256'] if n.startswith(('app/','fixtures/','verification/'))
            or n in {'server.py','worker.js','runtime_supervisor.py','transport.py','live_gateway.py'}]
    for name,config in configs.items():
        assert config['task']==base['task'] and config['model_options']==base['model_options']
        assert config['approval_policy']==base['approval_policy']=='withheld'
        assert json.loads((CASES[name]/'initial-files.json').read_text())==initial
        assert all(config['source_sha256'].get(n)==base['source_sha256'][n] for n in shared)
    assert configs['spring-ai-ordinary']['source_sha256']==configs['spring-ai-code']['source_sha256']
    def reduction(a,b):return str((Decimal(str(a))-Decimal(str(b)))/Decimal(str(a))*100)
    pairs={}
    for client in ['python','spring-ai']:
        a,b=rows[client+'-ordinary'],rows[client+'-code']
        pairs[client]={'cost_reduction_percent':reduction(a['estimated_usd'],b['estimated_usd']),
            'tokens_reduction_percent':reduction(a['total_tokens'],b['total_tokens']),
            'task_time_reduction_percent':reduction(a['client_elapsed_seconds'],b['client_elapsed_seconds']),
            'both_completed':a['workflow_complete'] and b['workflow_complete']}
    ledger=json.loads((CASES['spring-ai-code']/'budget-journal.json').read_text())
    grants=[g for g in ledger['task_authorizations'] if g['task'].startswith('spring-ai-')]
    assert len(grants)==2 and {g['baseline_usd'] for g in grants}=={'0.631606'}
    assert {g['additional_ceiling_usd'] for g in grants}=={'3.247210'}
    spring=sum((Decimal(rows['spring-ai-'+m]['estimated_usd']) for m in ['ordinary','code']),Decimal(0))
    all_successful=sum((Decimal(r['estimated_usd']) for r in rows.values()),Decimal(0))
    failed=metrics(ROOT/'results/live-20261210-pilot/python-ordinary')
    all_attempts=all_successful+Decimal(failed['estimated_usd'])
    assert all_attempts==Decimal(ledger['settled_usd']) and ledger['pending_reservations']==0
    assert spring<=Decimal('3.247210') and all_attempts<=Decimal('3.88')
    return {'scope':'One coding task per mode and host; descriptive pilot observations',
        'runs':rows,'within_host_code_mode_reductions':pairs,'matched_shared_files':len(shared),
        'earlier_small_task_study':previous_study(base['model_options']['model']),
        'same_initial_source_task_model_and_approval_policy':True,
        'spring_response_data_flattened_to_match_python':True,
        'sdk_wire_schema_metadata_identical_across_hosts':False,
        'accounting':{'spring_usage_usd':str(spring),'spring_allowance_usd':'3.247210',
            'remaining_spring_allowance_usd':str(Decimal('3.247210')-spring),
            'four_completed_runs_usage_usd':str(all_successful),'earlier_failure_usage_usd':failed['estimated_usd'],
            'all_five_attempts_usage_usd':str(all_attempts),'original_ceiling_usd':'3.88',
            'remaining_under_original_ceiling_usd':str(Decimal('3.88')-all_attempts),
            'all_attempts_provider_requests':len(ledger['requests']),'pending_reservations':0}}


if __name__=='__main__':print(json.dumps(compare(),indent=2))
