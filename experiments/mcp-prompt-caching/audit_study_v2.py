"""Recalculate the study from wire records, server events and trusted contracts."""
import argparse
import base64
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import statistics

from audit_preflight import actual_result, digest, load, need
from local_endpoint import root_value_span

ROOT = Path(__file__).resolve().parent
USAGE = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')


def parts(body, kind):
    return [p for m in body['messages'] if isinstance(m['content'], list)
            for p in m['content'] if p.get('type') == kind]


def audit(directory, current_source=True):
    run = load(directory / 'run.json')
    need(load(directory / 'status.json')['completed'], 'Incomplete run')
    live = run['kind'] == 'paid'
    need(run['model_replies_are_prepared'] != live, 'Wrong run type')
    for relative, sha in run['source_hashes'].items():
        need(hashlib.sha256((directory / 'sources' / relative).read_bytes()).hexdigest() == sha, 'Changed recorded source: ' + relative)
        if current_source:
            need(hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == sha, 'Current source differs from recorded run: ' + relative)
    config = run['config']
    cases = {c['id']: c for c in load(ROOT / 'demo/fixtures/acceptance-cases.json')}
    templates = load(ROOT / 'native-tool-templates.json')
    expected_schema = load(ROOT / 'demo/fixtures/answer-schema.json')
    system = 'Read the requested project record using a tool. Return only JSON with project, record_id and data from the actual tool result.'
    plan = run['plan']
    blocks = config['blocks'] if live else len(plan) // 6
    need(Counter((u['framework'], u['model']) for u in plan) == Counter({(f, m['id']): blocks for f in config['frameworks'] for m in config['models']}), 'Wrong unit allocation')
    need(len({u['namespace'] for u in plan}) == len(plan), 'Repeated cache namespace')
    need(len({len(u['namespace']) for u in plan}) == 1, 'Unequal namespace lengths')
    planned = {j['task_id']: (u, j) for u in plan for w in u['workers'] for j in w['jobs']}
    tasks = [load(p) for p in (directory / 'tasks').glob('*/task.json')]
    need(len(planned) == run['planned_tasks'] == len(tasks), 'Wrong task count')
    need(Counter(t['task_id'] for t in tasks) == Counter(planned.keys()), 'Wrong recorded task set')
    wire = [load(p) for p in sorted((directory / 'wire').glob('*.json'))]
    need(not any('gate_or_transport_error' in r or ('type' in r and 'path' in r) for r in wire), 'Gateway error in run')
    model = [r for r in wire if 'catalog' in r]
    mcp = [r for r in wire if 'domain' in r]
    need(len(model) == 2 * len(tasks), 'Missing or extra model attempts')
    grouped = defaultdict(list)
    for r in model:
        grouped[r['context']['task_id']].append(r)
    executions = {}
    for path in (directory / 'executions').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            event = json.loads(line)
            identity = event['result']['execution_id']
            need(identity not in executions, 'Duplicate execution identity')
            executions[identity] = event
    need(len(executions) == len(tasks), 'Wrong actual execution count')
    used = set()
    costs, usage_totals, timings = defaultdict(Decimal), defaultdict(Counter), defaultdict(list)
    summary = []
    clean_catalogs = defaultdict(set)
    cache_events = []
    response_ids = set()
    listing_counts = Counter()
    for task in tasks:
        identity = task['task_id']
        unit, job = planned[identity]
        for k, v in job.items():
            need(task[k] == v, 'Task context differs from plan')
        need(task['namespace'] == unit['namespace'] and task['framework'] == unit['framework'] and task['model'] == unit['model'], 'Wrong worker context')
        case = cases[job['case_id']]
        expected = {'project': case['arguments']['project'], 'record_id': case['arguments']['record_id'], 'data': case['data']}
        need(task['passed'] and task['answer'] == expected, 'Wrong checked answer')
        requests = grouped[identity]
        need(len(requests) == 2, 'Wrong task model call count')
        for request_index, row in enumerate(requests):
            need(row['context']['task_id'] == identity and all(row['context'][k] == task[k] for k in ['framework', 'model', 'namespace', 'arm', 'worker', 'block', 'pair', 'case_id']), 'Wrong capture context')
            body = row['request']
            raw = base64.b64decode(row['raw_request_base64'] if live else row['raw_body_base64'])
            need(json.loads(raw) == body, 'Raw request differs from parsed body')
            need(hashlib.sha256(root_value_span(raw, 'tools')).hexdigest() == row['raw_tools_sha256'], 'Wrong original tool bytes hash')
            tools = body['tools']
            need(len(tools) == len({t['name'] for t in tools}) == 18, 'Incomplete tool catalog')
            clean = [{k: v for k, v in t.items() if k != 'cache_control'} for t in tools]
            expected_tools = json.loads(json.dumps(templates[unit['framework']]))
            for t in expected_tools:
                domain, base = t['name'].split('_', 1)
                t['name'] = domain + '_' + unit['namespace'] + base
            need(clean == expected_tools, 'Changed native schema, description, name or order')
            clean_catalogs[(unit['framework'], unit['model'], unit['block'])].add(digest(clean))
            markers = [(i, t['cache_control']) for i, t in enumerate(tools) if 'cache_control' in t]
            need([i for i, _ in markers] == ([17] if task['arm'] == 'on' else []), 'Wrong cache marker placement')
            if markers:
                need(markers[0][1] == ({'type': 'ephemeral'} if unit['framework'] == 'langchain' else {'type': 'ephemeral', 'ttl': '5m'}), 'Wrong native cache marker')
            need('cache_control' not in body, 'Unexpected root cache marker')
            need(body['model'] == unit['model'] and body['max_tokens'] == 2048, 'Wrong model or output limit')
            need(body.get('thinking') == {'type': 'adaptive', 'display': 'omitted'}, 'Wrong thinking')
            need(body['output_config'] == {'effort': 'low', 'format': {'type': 'json_schema', 'schema': expected_schema}}, 'Wrong effort or output format')
            need(body['tool_choice'] == {'type': 'auto'} and body.get('service_tier') == 'standard_only', 'Wrong tool choice or service tier')
            need(body.get('stream') in (None, False) and body.get('temperature') is None, 'Unexpected sampling or streaming')
            normalized_system = body.get('system')
            if isinstance(normalized_system, str):
                normalized_system = [{'type': 'text', 'text': normalized_system}]
            need(normalized_system == [{'type': 'text', 'text': system}], 'Wrong system prompt or system marker')
            prompts = [m['content'] for m in body['messages'] if m['role'] == 'user']
            need(any(p == case['prompt'] or (isinstance(p, list) and any(x.get('text') == case['prompt'] for x in p)) for p in prompts), 'Wrong input question')
            if request_index == 0:
                need(not parts(body, 'tool_result') and not parts(body, 'tool_use'), 'First request already has a tool result')
            if live:
                need(row['real_provider_request'] is True and row['status'] == 200, 'Not a successful real provider response')
                response = row['response']
                need(json.loads(base64.b64decode(row['raw_response_base64'])) == response, 'Raw response differs from parsed body')
                need(response['id'] not in response_ids and not response['id'].startswith('msg_prepared'), 'Repeated or prepared response')
                response_ids.add(response['id'])
                need(response['model'] == unit['model'], 'Wrong response model')
                usage = response['usage']
                need(all(isinstance(usage.get(k), int) and usage[k] >= 0 for k in USAGE), 'Missing or invalid provider usage')
                rates = next(m['rates'] for m in config['models'] if m['id'] == unit['model'])
                charge = sum(Decimal(usage[k]) * Decimal(rates[k]) for k in USAGE) / Decimal(1000000)
                need(Decimal(row['estimated_usd']) == charge, 'Wrong recorded request charge')
                group = (unit['framework'], unit['model'], task['arm'])
                costs[group] += charge; usage_totals[group].update({k: usage[k] for k in USAGE})
                cache_events.append({'framework': unit['framework'], 'model': unit['model'], 'block': unit['block'],
                    'worker': task['worker'], 'arm': task['arm'], 'task_id': identity, 'turn': request_index, 'started': row['started'], **{k: usage[k] for k in USAGE}})
                if task['arm'] == 'off':
                    need(usage['cache_creation_input_tokens'] == usage['cache_read_input_tokens'] == 0, 'Cache-off control used provider caching')
        second = requests[1]['request']
        calls, results = parts(second, 'tool_use'), parts(second, 'tool_result')
        need(len(calls) == len(results) == 1 and calls[0]['id'] == results[0]['tool_use_id'], 'Wrong selected-call/result linkage')
        call = calls[0]
        normalized_args = {'record_id': '', 'detail': '', **call['input']}
        need(normalized_args == case['arguments'] and set(call['input']) <= {'project', 'record_id', 'detail'}, 'Wrong tool arguments')
        name = case['tool'].split('_', 1)[0] + '_' + unit['namespace'] + case['tool']
        need(call['name'] == name, 'Wrong selected tool')
        result = actual_result(results[0]); execution_id = result['execution_id']
        need(execution_id in executions and execution_id not in used, 'Missing or reused server execution')
        used.add(execution_id)
        event = executions[execution_id]
        need(event['tool'] == case['tool'] and event['arguments'] == case['arguments'] and event['result'] == result, 'Wrong actual server output')
        need({k: result[k] for k in expected} == expected, 'Incorrect backend data')
        tool_calls = [r for r in mcp if r['context'].get('task_id') == identity and r['request'].get('method') == 'tools/call']
        need(len(tool_calls) == 1 and tool_calls[0]['request']['params']['name'] == unit['namespace'] + case['tool'], 'Wrong MCP tools/call')
        need({'record_id': '', 'detail': '', **tool_calls[0]['request']['params'].get('arguments', {})} == case['arguments'], 'Wrong wire MCP arguments')
        actual_wire = json.loads(tool_calls[0]['response_raw'])['result']['structuredContent']
        need(actual_wire == result, 'Model did not receive wire MCP result')
        if live:
            first_response, final_response = [r['response'] for r in requests]
            selected = [p for p in first_response['content'] if p['type'] == 'tool_use']
            need(len(selected) == 1, 'Wrong number of model-selected calls')
            original_call = dict(selected[0])
            # caller is optional in ToolUseBlockParam. Spring AI omits only the
            # direct-caller annotation; preserve and check all call identity and
            # argument fields. Never ignore programmatic caller metadata.
            if original_call.get('caller') == {'type': 'direct'} and 'caller' not in calls[0]:
                original_call.pop('caller')
            need(original_call == calls[0] and first_response['stop_reason'] == 'tool_use', 'Client changed the selected model call')
            need(not any(p['type'] == 'tool_use' for p in final_response['content']), 'Unexpected extra model tool call')
            answer = ''.join(p.get('text', '') for p in final_response['content'] if p['type'] == 'text')
            need(json.loads(answer) == expected and final_response['stop_reason'] == 'end_turn', 'Provider final answer failed contract')
            need(requests[0]['ended'] <= event['time'] <= requests[1]['started'], 'Tool execution is not between model calls')
        listings = [r for r in mcp if r['context'].get('task_id') == identity and r['request'].get('method') == 'tools/list']
        need(len(listings) == 3 and {r['domain'] for r in listings} == {'release', 'build', 'docs'}, 'Wrong per-question MCP discovery count')
        for listing in listings:
            value = json.loads(listing['response_raw'])['result']
            need(listing['status'] == 200 and value['ttlMs'] == 0 and value['cacheScope'] == 'private', 'Unexpected server cache hints')
            need(len(value['tools']) == 6 and all(t['inputSchema']['additionalProperties'] is False for t in value['tools']), 'Wrong actual server schema')
            need(listing['request']['params']['_meta']['io.modelcontextprotocol/protocolVersion'] == '2026-07-28', 'Wrong protocol version')
            listing_counts[unit['framework']] += 1
        need(task['elapsed_ms'] > 0 and task['discovery_ms'] > 0 and task['ended'] >= task['started'], 'Invalid task timing')
        timings[(unit['framework'], unit['model'], task['arm'])].append(task['elapsed_ms'])
    need(used == set(executions), 'Unused or extra tool executions')
    need(all(len(v) == 1 for v in clean_catalogs.values()), 'Catalog changed between on/off or worker processes')
    for unit in plan:
        unit_tasks = [t for t in tasks if t['namespace'] == unit['namespace']]
        need(Counter((t['case_id'], t['arm']) for t in unit_tasks) == Counter((c, a) for c in cases for a in ['off', 'on']), 'Wrong paired questions')
        need(len({t['pid'] for t in unit_tasks}) == 2, 'Worker did not restart')
        need(all(len({t['pid'] for t in unit_tasks if t['worker'] == w}) == 1 for w in [0, 1]), 'Wrong worker process grouping')
        on_first = sum(w['jobs'][i]['arm'] == 'on' for w in unit['workers'] for i in [0, 2, 4])
        need(on_first == 3, 'Unbalanced on/off pair order')
    if live:
        ledger_path = directory / 'provider-ledger.jsonl'
        ledger = [json.loads(line) for line in ledger_path.read_text().splitlines()]
        run_ledger = ledger
        need({r['response_id'] for r in run_ledger} == response_ids and len(run_ledger) == len(response_ids), 'Ledger omits or duplicates a billed response')
        need(sum(Decimal(r['estimated_usd']) for r in run_ledger) == sum(costs.values()), 'Ledger charge differs from wire recalculation')
        for framework in config['frameworks']:
            for m in config['models']:
                model_id = m['id']; off = (framework, model_id, 'off'); on = (framework, model_id, 'on')
                events = [e for e in cache_events if e['framework'] == framework and e['model'] == model_id and e['arm'] == 'on']
                need(any(e['cache_creation_input_tokens'] > 0 for e in events), 'No cold cache write observed')
                need(any(e['cache_read_input_tokens'] > 0 and e['worker'] == 1 for e in events), 'No cache read after worker restart')
                saving = (costs[off] - costs[on]) / costs[off] * 100
                summary.append({'framework': framework, 'model': model_id, 'tasks_per_arm': len(timings[on]),
                    'off_usd': str(costs[off]), 'on_usd': str(costs[on]), 'saving_percent': float(saving),
                    'off_usage': dict(usage_totals[off]), 'on_usage': dict(usage_totals[on]),
                    'off_median_task_ms': statistics.median(timings[off]), 'on_median_task_ms': statistics.median(timings[on]),
                    'block_costs': [{'block': b, **{arm: str(sum(Decimal(r['estimated_usd']) for r in model if r['context']['framework'] == framework and r['context']['model'] == model_id and r['context']['arm'] == arm and r['context']['block'] == b)) for arm in ['off', 'on']}} for b in range(blocks)]})
    return {'passed': True, 'kind': run['kind'], 'tasks': len(tasks), 'model_requests': len(model),
        'real_provider_calls': len(model) if live else 0, 'actual_mcp_executions': len(executions),
        'discovery_calls': dict(listing_counts), 'all_answers_checked': True, 'native_schemas_preserved': True,
        'worker_restart_checked': True, 'estimated_usage_charge_usd': str(sum(costs.values())),
        'summary': summary, 'cache_events': cache_events,
        'limits': ['Fictional read-only records; six question meanings.', 'Three batches per framework and model.',
            'Estimated usage charges at published standard prices, not an invoice.',
            'No ranking across frameworks; native schemas and result encodings differ.',
            'Complete-task timing includes discovery and two non-streamed API calls; not time to first token.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--allow-current-source-changes', action='store_true')
    args = parser.parse_args()
    report = audit(args.run.resolve(), not args.allow_current_source_changes)
    (args.run / 'audit.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'cache_events'}, indent=2))
