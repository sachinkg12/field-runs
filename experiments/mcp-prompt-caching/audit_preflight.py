"""Check raw HTTP captures against fictional contracts and actual MCP executions."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
from local_endpoint import root_value_span


ROOT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text())


def need(value, message):
    if not value:
        raise RuntimeError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def actual_result(block):
    content = block['content']
    if isinstance(content, list):
        content = ''.join(p.get('text', '') for p in content)
    result = json.loads(content)
    return result.get('structuredContent', result)


def audit(directory):
    need(load(directory / 'status.json')['completed'], 'Incomplete preflight')
    run = load(directory / 'run.json')
    need(run['real_provider_calls'] == 0 and not run['usage_values_are_measurements'], 'Wrong run kind')
    if 'source_hashes' in run:
        for relative, expected_hash in run['source_hashes'].items():
            need(hashlib.sha256((directory / 'sources' / relative).read_bytes()).hexdigest() == expected_hash, 'Changed recorded source')
            need(hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == expected_hash, 'Source differs from recorded run')
    cases = {c['id']: c for c in load(ROOT / 'demo/fixtures/acceptance-cases.json')}
    operations = {c['tool'] for c in load(ROOT / 'demo/fixtures/operation-contracts.json')}
    need(len(operations) == 18, 'Wrong trusted operation set')
    wire = [load(p) for p in sorted((directory / 'wire').glob('*.json'))]
    need(not any('type' in d and 'message' in d and 'path' in d for d in wire), 'Endpoint error in recordings')
    model = [d for d in wire if 'catalog' in d]
    mcp = [d for d in wire if 'domain' in d]
    need(len(model) == 48, 'Missing or extra captured model request')
    executions = {}
    for path in (directory / 'executions').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            item = json.loads(line)
            key = item['result']['execution_id']
            need(key not in executions, 'Duplicate server execution')
            executions[key] = item
    need(len(executions) == 24, 'Missing or extra actual tool execution')
    used = set()
    settings = []
    summaries = []
    default_hints = set()
    for item in mcp:
        if item['request'].get('method') == 'tools/list' and item['status'] == 200:
            result = json.loads(item['response_raw'])['result']
            default_hints.add((result['ttlMs'], result['cacheScope']))
            need(len(result['tools']) == 6, 'Wrong server listing')
            version = item['request']['params']['_meta']['io.modelcontextprotocol/protocolVersion']
            need(version == '2026-07-28', 'Wrong MCP protocol')
    need(default_hints == {(0, 'private')}, 'Unexpected server cache defaults')
    for framework in ('langchain', 'spring-ai'):
        discovered = load(directory / (framework + '-discovery.json'))['records']
        need(len(discovered) == 3, 'Missing discovery condition')
        fingerprints = []
        for record in discovered:
            tools = record['tools']
            names = [t['name'] for t in tools]
            need(len(names) == len(set(names)) == 18, 'Incomplete or duplicate discovered tools')
            need(all(sum(name.endswith(op) for name in names) == 1 for op in operations), 'Wrong discovered operation set')
            groups = list(dict.fromkeys(name.split('_')[0] for name in names))
            need(groups == ['release', 'build', 'docs'], 'Changed configured group order')
            fingerprints.append(digest(tools))
            calls = [d for d in mcp if d['context']['framework'] == framework
                     and d['context']['phase'] == record['phase'] and d['request'].get('method') == 'tools/list']
            need(len(calls) == 3 and {d['domain'] for d in calls} == {'release', 'build', 'docs'}, 'Discovery did not reach each server')
        need(len(set(fingerprints)) == 1, 'Definitions changed across reply delays')
        discovered_names = [t['name'] for t in discovered[0]['tools']]
        task_records = load(directory / (framework + '-requests.json'))['records']
        need(len(task_records) == 12, 'Missing complete task result')
        need(Counter((t['arm'], t['case_id']) for t in task_records) == Counter((a, c) for a in ('off', 'on') for c in cases), 'Wrong task set')
        framework_requests = [d for d in model if d['context']['framework'] == framework]
        catalog_fingerprints = set()
        for arm in ('off', 'on'):
            for case_id, case in cases.items():
                requests = [d for d in framework_requests if d['context']['arm'] == arm and d['context']['case_id'] == case_id]
                need(len(requests) == 2, 'Wrong model request count for task')
                first, second = (d['request'] for d in requests)
                for captured in requests:
                    request = captured['request']
                    raw = base64.b64decode(captured['raw_body_base64'])
                    need(json.loads(raw) == request, 'Raw body and parsed request differ')
                    span = root_value_span(raw, 'tools')
                    need(json.loads(span) == request['tools'], 'Wrong raw tool span')
                    need(hashlib.sha256(span).hexdigest() == captured['raw_tools_sha256'], 'Wrong raw tools fingerprint')
                    tools = request['tools']
                    need(len(tools) == len({t['name'] for t in tools}) == 18, 'Dropped or duplicate tool in model request')
                    need([t['name'] for t in tools] == discovered_names, 'Outgoing order differs from discovered order')
                    need(all(sum(t['name'].endswith(op) for t in tools) == 1 for op in operations), 'Wrong outgoing operation set')
                    markers = [i for i, t in enumerate(tools) if 'cache_control' in t]
                    need(markers == ([17] if arm == 'on' else []), 'Wrong cache point')
                    if markers:
                        need(tools[17]['cache_control']['type'] == 'ephemeral', 'Wrong cache marker type')
                        need(tools[17]['cache_control'].get('ttl', '5m') == '5m', 'Wrong cache lifetime')
                    clean = [{k: v for k, v in t.items() if k != 'cache_control'} for t in tools]
                    catalog_fingerprints.add(digest(clean))
                    selected = {k: request.get(k) for k in ['model', 'thinking', 'output_config', 'max_tokens', 'service_tier', 'temperature', 'stream', 'tool_choice']}
                    need(selected['model'] == 'claude-sonnet-5-5' and selected['max_tokens'] == 2048, 'Wrong model or output limit')
                    need(selected['thinking'] == {'type': 'adaptive', 'display': 'omitted'}, 'Wrong thinking')
                    need(selected['output_config']['effort'] == 'low', 'Wrong effort')
                    need(selected['service_tier'] == 'standard_only' and selected['stream'] in (None, False), 'Wrong tier or streaming')
                    need(selected['temperature'] is None, 'Unexpected sampling setting')
                    need(selected['tool_choice'] == {'type': 'auto'}, 'Wrong tool choice')
                    need(selected['output_config']['format']['schema'] == load(ROOT / 'demo/fixtures/answer-schema.json'), 'Wrong output schema')
                    settings.append(digest(selected))
                need(first['tools'] == second['tools'], 'Definitions changed within task')
                blocks = [p for m in second['messages'] if isinstance(m['content'], list) for p in m['content']]
                calls = [p for p in blocks if p.get('type') == 'tool_use']
                results = [p for p in blocks if p.get('type') == 'tool_result']
                need(len(calls) == len(results) == 1, 'Missing or extra tool linkage')
                need(calls[0]['id'] == results[0]['tool_use_id'], 'Wrong result linkage')
                need(calls[0]['name'].endswith(case['tool']) and calls[0]['input'] == case['arguments'], 'Wrong selected operation or arguments')
                value = actual_result(results[0])
                identity = value['execution_id']
                need(identity in executions and identity not in used, 'Missing or reused actual server execution')
                used.add(identity)
                server = executions[identity]
                need(server['tool'] == case['tool'] and server['arguments'] == case['arguments'], 'Wrong server execution')
                need(server['result'] == value, 'Model received a different server result')
                expected = {'project': case['arguments']['project'], 'record_id': case['arguments']['record_id'], 'data': case['data']}
                need({k: value[k] for k in expected} == expected, 'Wrong backend data')
                task = next(t for t in task_records if t['arm'] == arm and t['case_id'] == case_id)
                need(task['passed'] and task['answer'] == expected, 'Wrong final answer')
        need(len(catalog_fingerprints) == 1, 'Catalog changed across cache conditions')
        failure = load(directory / (framework + '-failure.json'))['records']
        need(failure[0]['blocked_before_model'], 'Missing-server condition was accepted')
        if framework == 'spring-ai':
            need([r['count'] for r in failure] == [12, 12, 18], 'Wrong cool-down observations')
            cooldown = [d for d in mcp if d['context']['framework'] == framework and d['context']['phase'] == 'unavailable-cooldown']
            need(not any(d['domain'] == 'release' for d in cooldown), 'Failed server was retried during cool-down')
            failed = [d for d in mcp if d['context']['framework'] == framework and d['context']['phase'] == 'unavailable-first' and d['domain'] == 'release']
            restored = [d for d in mcp if d['context']['framework'] == framework and d['context']['phase'] == 'unavailable-restored' and d['domain'] == 'release']
            need(len(failed) == len(restored) == 1 and failed[0]['status'] == 503 and restored[0]['status'] == 200, 'Wrong failure or recovery exchange')
            need(restored[0]['started'] - failed[0]['ended'] >= 30, 'Default cool-down was not observed')
        need(not any(d['context']['framework'] == framework and d['context']['phase'].startswith('unavailable') for d in model), 'Model requested with unavailable server')
        discoveries = [d for d in mcp if d['context']['framework'] == framework and d['context']['phase'] == 'request' and d['request'].get('method') == 'tools/list']
        summaries.append({'framework': framework, 'checked_tasks': 12, 'prepared_model_requests': len(framework_requests),
                          'actual_tool_executions': 12, 'task_discovery_calls': len(discoveries),
                          'outgoing_catalog_fingerprint': next(iter(catalog_fingerprints)),
                          'missing_server_blocked_before_model': True})
    need(len(set(settings)) == 1, 'Model-affecting settings do not match across requests')
    need(used == set(executions), 'Unmatched actual server executions')
    return {'passed': True, 'kind': 'free_preflight_with_prepared_model_replies',
            'actual_provider_calls': 0, 'measured_cache_hits_or_savings': False,
            'matched_model_settings': True, 'server_ttl_ms': 0, 'server_cache_scope': 'private',
            'frameworks': summaries, 'wire_bytes_are_not_provider_token_counts': True,
            'paid_completions_in_this_run': 0, 'schema_equivalence_is_not_assumed': True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.run)
    (args.run / 'audit.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
