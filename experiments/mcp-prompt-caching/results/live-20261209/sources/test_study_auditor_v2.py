"""Corrupt recorded evidence deliberately; every copy must fail the audit."""
import argparse
import base64
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile

from audit_study_v2 import audit


def rewrite(path, fn):
    value = json.loads(path.read_text()); fn(value)
    path.write_text(json.dumps(value, indent=2) + '\n')


def rewrite_model(path, fn):
    import hashlib
    from local_endpoint import root_value_span
    def change(value):
        fn(value['request'])
        raw = json.dumps(value['request']).encode()
        key = 'raw_request_base64' if 'raw_request_base64' in value else 'raw_body_base64'
        value[key] = base64.b64encode(raw).decode()
        value['raw_tools_sha256'] = hashlib.sha256(root_value_span(raw, 'tools')).hexdigest()
    rewrite(path, change)


def mutations(run):
    wire = sorted((run / 'wire').glob('*provider.json')) or sorted((run / 'wire').glob('*model.json'))
    model = wire[0].relative_to(run)
    task = next((run / 'tasks').glob('*/task.json')).relative_to(run)
    source = Path('sources/paid_langchain_worker.py')
    cases = [
        ('wrong checked answer', lambda r: rewrite(r / task, lambda v: v.update(answer={}))),
        ('missing model request', lambda r: (r / model).unlink()),
        ('changed native schema', lambda r: rewrite_model(r / model, lambda v: v['tools'][0]['input_schema'].update(additionalProperties=True))),
        ('missing actual execution', lambda r: next((r / 'executions').glob('*.jsonl')).unlink()),
        ('wrong model', lambda r: rewrite_model(r / model, lambda v: v.update(model='wrong-model'))),
        ('wrong cache marker', lambda r: rewrite_model(r / model, lambda v: v['tools'][0].update(cache_control={'type': 'ephemeral'}))),
        ('source changed', lambda r: (r / source).write_text('changed source')),
        ('worker not restarted', lambda r: [rewrite(p, lambda v: v.update(pid=1)) for p in (r / 'tasks').glob('*/task.json')]),
        ('wrong discovery TTL', lambda r: corrupt_ttl(r)),
        ('consistent wrong backend data', lambda r: corrupt_result(r)),
    ]
    if (run / wire[0].relative_to(run)).name.endswith('provider.json'):
        cases += [('wrong price calculation', lambda r: rewrite(r / model, lambda v: v.update(estimated_usd='0'))),
                  ('prepared response claimed as live', lambda r: rewrite(r / model, lambda v: v.update(real_provider_request=False))),
                  ('wrong actual model call', lambda r: corrupt_response(r, False)),
                  ('programmatic caller cannot be ignored', lambda r: corrupt_response(r, True))]
    return cases


def corrupt_response(directory, caller_only):
    for path in sorted((directory / 'wire').glob('*provider.json')):
        row = json.loads(path.read_text())
        if row['context']['framework'] != 'spring-ai': continue
        calls = [p for p in row['response']['content'] if p['type'] == 'tool_use']
        if not calls: continue
        if caller_only: calls[0]['caller'] = {'type': 'code_execution_20260120', 'tool_id': 'wrong'}
        else: calls[0]['input']['project'] = 'wrong-project'
        row['raw_response_base64'] = base64.b64encode(json.dumps(row['response']).encode()).decode()
        path.write_text(json.dumps(row)); return
    raise AssertionError('No Spring AI tool selection found')


def corrupt_ttl(directory):
    for p in sorted((directory / 'wire').glob('*mcp.json')):
        v = json.loads(p.read_text())
        if v['request'].get('method') == 'tools/list':
            response = json.loads(v['response_raw']); response['result']['ttlMs'] = 5000
            v['response_raw'] = json.dumps(response); p.write_text(json.dumps(v)); return


def corrupt_result(directory):
    # Alter the result consistently in the model body, raw bytes, MCP wire and
    # server event. Only checking the IDs would wrongly accept this corruption.
    from local_endpoint import root_value_span
    import hashlib
    selected = None
    for path in sorted((directory / 'wire').glob('*.json')):
        row = json.loads(path.read_text())
        if 'catalog' not in row:
            continue
        for m in row['request']['messages']:
            if not isinstance(m['content'], list):
                continue
            for p in m['content']:
                if p.get('type') != 'tool_result':
                    continue
                content = p['content']
                text = content if isinstance(content, str) else ''.join(x.get('text', '') for x in content)
                envelope = json.loads(text); result = envelope.get('structuredContent', envelope)
                selected = result['execution_id']; result['data'] = {'wrong': True}
                p['content'] = json.dumps(envelope)
                raw = json.dumps(row['request']).encode()
                key = 'raw_request_base64' if 'raw_request_base64' in row else 'raw_body_base64'
                row[key] = base64.b64encode(raw).decode()
                row['raw_tools_sha256'] = hashlib.sha256(root_value_span(raw, 'tools')).hexdigest()
                path.write_text(json.dumps(row)); break
            if selected: break
        if selected: break
    assert selected
    for path in (directory / 'executions').glob('*.jsonl'):
        events = [json.loads(line) for line in path.read_text().splitlines()]
        for event in events:
            if event['result']['execution_id'] == selected: event['result']['data'] = {'wrong': True}
        path.write_text(''.join(json.dumps(e) + '\n' for e in events))
    for path in (directory / 'wire').glob('*mcp.json'):
        row = json.loads(path.read_text())
        if row['request'].get('method') != 'tools/call': continue
        response = json.loads(row['response_raw'])
        if response['result'].get('structuredContent', {}).get('execution_id') == selected:
            response['result']['structuredContent']['data'] = {'wrong': True}
            row['response_raw'] = json.dumps(response); path.write_text(json.dumps(row))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args(); results = []
    audit(args.run.resolve())
    for label, mutate in mutations(args.run):
        with tempfile.TemporaryDirectory(prefix='field-runs-audit-') as tmp:
            copy = Path(tmp) / 'copy'; shutil.copytree(args.run, copy)
            mutate(copy)
            try:
                audit(copy)
            except (RuntimeError, KeyError, ValueError) as error:
                results.append({'case': label, 'rejected': True, 'reason': str(error)[:180]})
            else:
                raise AssertionError('Auditor accepted corruption: ' + label)
    report = {'passed': True, 'corrupted_copies_rejected': len(results), 'cases': results}
    (args.run / 'auditor-mutation-checks.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
