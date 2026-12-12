#!/usr/bin/env python3
"""Check published provider records offline; never contact a model or run generated code."""
from audit_runtime import require_assertions
require_assertions(__debug__)

from collections import Counter, defaultdict
from decimal import Decimal as D
import csv
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import tempfile

from clients.contracts import Definition
from controlled_audit import ControlledAuditProtocol, validate_plan
from credential_smoke import CATALOG
from live_audit import Evidence
from native_models import CODECS

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'results/controlled-20261212'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def safe_path(name):
    p = PurePosixPath(name)
    if not name or p.is_absolute() or '..' in p.parts or '\\' in name:
        raise ValueError('Recording path must stay within its temporary directory')
    return p


def write_files(root, files):
    for name, text in files.items():
        path = root / safe_path(name)
        if not isinstance(text, str):
            raise ValueError('A recorded file must contain text')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def lines(text):
    return [json.loads(s) for s in text.splitlines() if s]


def audit_packet(packet, source, plan, plan_hash, directory, identities):
    """Replay model history and application checks without private funding records."""
    files = packet['files']
    config = json.loads(files['configuration.json'])
    row = packet['row']
    assert config['kind'] == 'actual-provider' and config['protocol'] == 'controlled-python-v2'
    assert packet['attempt'] == row['attempt'] == config['controlled']['row']['attempt']
    assert config['controlled']['row'] == row_projection(row, plan)
    assert config['controlled']['plan_sha256'] == plan_hash
    assert config['task_id'] == 'controlled:' + packet['attempt']
    assert config['approval_policy'] == 'withheld' and config['request_policy_version'] == 2
    assert all(config[k] == row[k] for k in ['provider', 'model', 'workload', 'mode'])
    frozen = plan['prompts'][row['workload']]
    assert all(config[k] == frozen[k] for k in ['task', 'system', 'output_limit'])
    assert config['source_sha256'] == {name: sha(text.encode()) for name, text in source.items()}
    write_files(directory, files)
    write_files(directory / 'source', source)
    events = lines(files['client-events.jsonl'])
    responses = [e['content'] for e in events if e['event'] == 'model-response']
    dispatches = [e['call'] for e in events if e['event'] == 'dispatch']
    results = [e for e in events if e['event'] == 'tool-result']
    assert not [e for e in events if e['event'] == 'tool-error']
    proposed = [b for bs in responses for b in bs if b['type'] == 'tool_use']
    ids = {b['id']: b for b in proposed}
    assert len(ids) == len(proposed) == len(dispatches) == len(results)
    assert len({b['id'] for b in dispatches}) == len(dispatches)
    assert all(b == ids.get(b['id']) for b in dispatches)
    by_id = {e['tool_use_id']: e for e in results}
    assert set(by_id) == set(ids) and len(by_id) == len(results)
    provider = CATALOG[config['provider']]
    codec = CODECS[config['provider']]()
    protocol = ControlledAuditProtocol()
    tools = [Definition(t['name'], t['description'], t['input_schema']) for t in config['tool_definitions']]
    history = codec.user(config['task'])
    folders = sorted((directory / 'native-requests').iterdir())
    assert [p.name for p in folders] == [f'{i:03d}' for i in range(1, len(folders) + 1)]
    assert len(folders) == len(responses)
    total = D(0)
    usage = {'input': 0, 'output': 0, 'cached': 0}
    for i, folder in enumerate(folders):
        body_raw = (folder / 'request.json').read_bytes()
        response_raw = (folder / 'response.json').read_bytes()
        body, response = json.loads(body_raw), json.loads(response_raw)
        receipt = json.loads((folder / 'receipt.json').read_text())
        assert sha(body_raw) == receipt['request_sha256']
        assert sha(response_raw) == receipt['response_sha256']
        assert receipt['status'] == 200 and 'error_type' not in receipt
        assert receipt['transport_kind'] == 'actual-provider' and receipt['endpoint'] == provider.endpoint
        assert response['model'] == config['model'] == provider.model
        identity = response['id']
        assert isinstance(identity, str) and identity and identity not in identities
        assert not any(s in identity.lower() for s in ['fixture', 'prepared'])
        identities.add(identity)
        expected = codec.payload(provider.model, config['system'], history, tools, config['output_limit'])
        protocol.validate_request(body, expected, config, i)
        u, cost = protocol.account(provider, response, config['output_limit'])
        assert u == receipt['usage'] and cost == D(receipt['estimated_usd'])
        assert protocol.forwarded(folder, response, u, config, i)
        assert codec.normalize(response) == responses[i]
        total += cost
        for name, value in u.items():
            usage[name] = usage.get(name, 0) + value
        history.extend(codec.assistant(response))
        actions = [b for b in responses[i] if b['type'] == 'tool_use']
        if actions:
            blocks = [{'type': 'tool_result', 'tool_use_id': b['id'],
                       'content': json.dumps(by_id[b['id']]['result'])} for b in actions]
            history.extend(codec.results(blocks, {b['id']: b['name'] for b in actions}))
    runtime = json.loads(files['runtime-executions.json'])
    programs = Counter(sha(b['input']['code'].encode()) for b in dispatches if b['name'] == 'codemode')
    opened, finished = {}, {}
    for event in runtime:
        assert event['task_fingerprint'] == config['task_fingerprint']
        if event['event'] == 'opened':
            assert event['execution_id'] not in opened
            opened[event['execution_id']] = event
        if event['event'] == 'result':
            assert event['execution_id'] not in finished
            finished[event['execution_id']] = event['result']
    assert Counter(e['code_sha256'] for e in opened.values()) == programs
    for result in results:
        assert result['name'] == ids[result['tool_use_id']]['name']
        if result['name'] == 'codemode':
            value = result['result']; identity = value['execution_id']
            assert value.get('execution_closed') is True and finished[identity] == value
            assert opened[identity]['code_sha256'] == sha(ids[result['tool_use_id']]['input']['code'].encode())
    parents = set(opened)
    if config['ordinary_execution_id']:
        parents.add(config['ordinary_execution_id'])
    execution = json.loads(files['execution.json'])
    assert execution['client_returncode'] == 0
    evidence = Evidence(directory, config, json.loads(files['state.json']), events, [], {}, {'parents': parents})
    protocol.validate_application(evidence)
    calculated = {'estimated_usd': str(total), 'usage': usage, 'model_requests': len(folders),
                  'tool_calls': len(dispatches), **execution, **{k:v for k,v in evidence.facts.items() if k != 'parents'}}
    for key in ['estimated_usd', 'usage', 'model_requests', 'tool_calls', 'client_returncode',
                'client_elapsed_ms', 'total_elapsed_ms', 'tool_operations', 'checked_operations',
                'denied_operations', 'rejected_operations', 'failed_operations', 'workflow_complete']:
        assert calculated[key] == row[key], (packet['attempt'], key)
    assert row['workflow_complete'] and row['condition_valid']
    return row


def row_projection(row, plan):
    matches = [r for r in plan['schedule'] if r['attempt'] == row['attempt']]
    assert len(matches) == 1
    expected = matches[0]
    assert all(row[k] == v for k, v in expected.items())
    return expected


def verify(data=DATA):
    bundle = json.loads(gzip.decompress((data / 'recordings.json.gz').read_bytes()))
    assert bundle['format'] == 1 and bundle['kind'] == 'actual-provider-recordings'
    plan_raw = (ROOT / 'plans/2026-12-12-controlled-final-candidate-schedule.json').read_bytes()
    plan = json.loads(plan_raw); validate_plan(plan)
    assert len(bundle['packets']) == len(plan['schedule']) == 64
    assert len({p['attempt'] for p in bundle['packets']}) == 64
    assert {p['attempt'] for p in bundle['packets']} == {r['attempt'] for r in plan['schedule']}
    identities, rows = set(), []
    with tempfile.TemporaryDirectory(prefix='field-runs-recorded-') as temporary:
        for packet in bundle['packets']:
            folder = Path(temporary) / packet['attempt']; folder.mkdir()
            rows.append(audit_packet(packet, bundle['source'], plan, sha(plan_raw), folder, identities))
    assert len(identities) == 547
    comparisons = json.loads((data / 'comparison.json').read_text())['comparisons']
    for comparison in comparisons:
        group = [r for r in rows if r['provider'] == comparison['provider'] and r['workload'] == comparison['workload']
                 and ('off' if r['cache_policy'].endswith('-off') else 'on') == comparison['cache']]
        pairs = defaultdict(dict)
        for row in group: pairs[row['pair']][row['mode']] = row
        assert len(pairs) == 4 and all(set(p) == {'ordinary', 'code'} for p in pairs.values())
        totals = {mode: sum((D(p[mode]['estimated_usd']) for p in pairs.values()), D(0)) for mode in ['ordinary','code']}
        for mode in totals:
            assert totals[mode] / 4 == D(comparison[mode + '_mean_usd'])
        assert 100 * (totals['ordinary'] - totals['code']) / totals['ordinary'] == D(comparison['saving_percent_of_total_ordinary_cost'])
    csv_rows = list(csv.DictReader((data / 'measurements.csv').open()))
    assert len(csv_rows) == 64
    # The CSV keeps human-readable cache labels and individual cost/timing columns.
    assert {r['attempt'] for r in csv_rows} == {r['attempt'] for r in rows}
    for saved in csv_rows:
        actual = next(r for r in rows if r['attempt'] == saved['attempt'])
        for key in ['estimated_usd','model_requests','tool_calls','tool_operations','client_elapsed_ms','total_elapsed_ms']:
            assert D(saved[key]) == D(str(actual[key]))
        for column, key in [('input_tokens','input'),('output_tokens','output'),('cached_input_tokens','cached'),('write_5m','write_5m'),('write_1h','write_1h'),('write_30m','write_30m'),('write_12h','write_12h')]:
            assert D(saved[column]) == D(actual['usage'].get(key, 0))
        for key in ['provider','model','workload','cache_policy','mode']:
            assert saved[key] == actual[key]
    result = {'tasks':len(rows),'model_requests':len(identities),
              'estimated_usd':str(sum((D(r['estimated_usd']) for r in rows),D(0))),
              'tool_operations':sum(r['tool_operations'] for r in rows),
              'denied_operations':sum(r['denied_operations'] for r in rows),
              'rejected_operations':sum(r['rejected_operations'] for r in rows),
              'all_saved_result_checks_passed':True,'new_model_api_calls':0,
              'private_funding_journals_included':False}
    assert result['estimated_usd'] == '5.7830323'
    return result


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2))
