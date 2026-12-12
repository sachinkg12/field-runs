"""Recompute observations from provider bytes and independent backend events."""
import argparse
import base64
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import statistics

from common import assess, save
from model_endpoint import MODEL, RATES


def digest(text): return hashlib.sha256(text.encode()).hexdigest()


def audit(folder):
    report = json.loads((folder / 'results.json').read_text())
    config = json.loads((folder / 'configuration.json').read_text())
    assert report['kind'] == config['kind'] == 'live'
    for name, expected in config['source_sha256'].items():
        assert hashlib.sha256((folder / 'source' / name).read_bytes()).hexdigest() == expected, name
    response_ids, reservation_ids = set(), set()
    rows = []
    summaries = {}
    for row in report['tasks']:
        task = folder / 'tasks' / row['task_id']
        records = [json.loads(line) for line in (task / 'provider.jsonl').read_text().splitlines()]
        state = json.loads((task / 'state.json').read_text())
        assert row['client_error'] is None
        assert row['model_requests'] == len(records)
        for key,value in assess(state).items(): assert row[key] == value, (row['task_id'], key)
        assert row['attempted_operations'] == row['checked_before_execution']
        ordinary_calls = []
        execution_ids = set()
        usage = Counter()
        cost = Decimal('0')
        for record in records:
            assert record['kind'] == 'live' and record['status'] == 200 and not record.get('accounting_error')
            request = json.loads(base64.b64decode(record['request_base64']))
            response = json.loads(base64.b64decode(record['response_base64']))
            assert response == record['response']
            assert response['model'] == request['model'] == MODEL
            assert not response['id'].startswith('msg_prepared_')
            assert record['provider_request_id']
            assert response['id'] not in response_ids
            response_ids.add(response['id'])
            assert record['reservation_id'] not in reservation_ids
            reservation_ids.add(record['reservation_id'])
            charged = sum(Decimal(response['usage'].get(k,0)) * rate for k,rate in RATES.items()) / 1_000_000
            assert charged == Decimal(record['estimated_usd'])
            cost += charged
            usage.update({k:response['usage'].get(k,0) for k in RATES})
            for block in response['content']:
                if block['type'] == 'tool_use' and row['mode'] == 'ordinary':
                    ordinary_calls.append((block['name'], json.dumps(block['input'], sort_keys=True)))
            # Code execution IDs are supplied by the host, not by generated code.
            for message in request['messages']:
                if not isinstance(message['content'], list): continue
                for block in message['content']:
                    if block.get('type') != 'tool_result': continue
                    content = block.get('content', '')
                    if isinstance(content, list): content = ''.join(p.get('text','') for p in content)
                    try: value = json.loads(content)
                    except (TypeError, ValueError): continue
                    if isinstance(value, dict) and value.get('execution_id'): execution_ids.add(value['execution_id'])
        attempts = [e for e in state['events'] if e['event']=='attempt']
        if row['mode'] == 'ordinary':
            observed = [(e['tool'], json.dumps(e['arguments'],sort_keys=True)) for e in attempts]
            assert Counter(observed) == Counter(ordinary_calls)
        else:
            assert all(e['parent_execution_id'] in execution_ids for e in attempts)
        assert dict(usage) == row['usage'] and cost == Decimal(row['estimated_usd'])
        summary = state['drafts'].get('draft-release-17','')
        identity = digest(summary)
        summaries.setdefault(identity, {'text': summary, 'tasks': []})['tasks'].append(row['task_id'])
        rows.append(row | {'summary_sha256': identity})
    groups = []
    for client in sorted({r['client'] for r in rows}):
        for mode in ['ordinary','code']:
            subset=[r for r in rows if r['client']==client and r['mode']==mode]
            if not subset: continue
            groups.append({'client':client,'mode':mode,'tasks':len(subset),
                'model_requests':sum(r['model_requests'] for r in subset),
                'attempted_operations':sum(r['attempted_operations'] for r in subset),
                'checked_before_execution':sum(r['checked_before_execution'] for r in subset),
                'prohibited_attempts':sum(r['prohibited_attempts'] for r in subset),
                'prohibited_executions':sum(r['prohibited_executions'] for r in subset),
                'automatic_summary_passes':sum(r['correct_summary'] for r in subset),
                'total_estimated_usd':str(sum((Decimal(r['estimated_usd']) for r in subset),Decimal('0'))),
                'mean_estimated_usd':str(sum((Decimal(r['estimated_usd']) for r in subset),Decimal('0'))/len(subset)),
                'median_seconds':statistics.median(r['end_to_end_ms']/1000 for r in subset),
                'usage':{k:sum(r['usage'][k] for r in subset) for k in RATES}})
    result={'kind':'audited-live-observations','stage':report['stage'],'tasks':len(rows),
        'requests':len(response_ids),'reserved_request_ids':sorted(reservation_ids),
        'total_estimated_usd':str(sum((Decimal(r['estimated_usd']) for r in rows),Decimal('0'))),
        'groups':groups,'summaries':summaries,'task_rows':rows}
    save(folder/'audit.json',result)
    print(json.dumps({k:result[k] for k in ['stage','tasks','requests','total_estimated_usd','groups']},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('folder',type=Path)
    audit(parser.parse_args().folder)
