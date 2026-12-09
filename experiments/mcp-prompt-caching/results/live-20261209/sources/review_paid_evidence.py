"""Additional source-based challenges and cost decomposition, after the live run."""
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import statistics

from audit_study_v2 import audit, parts
from audit_preflight import load, need

ROOT = Path(__file__).resolve().parent


def review(directory):
    checked = audit(directory)
    need(checked['kind'] == 'paid', 'Review requires real provider evidence')
    run = load(directory / 'run.json')
    records = [load(p) for p in sorted((directory / 'wire').glob('*.json'))]
    model = [r for r in records if r.get('real_provider_request')]
    mcp = [r for r in records if 'domain' in r]
    tasks = [load(p) for p in (directory / 'tasks').glob('*/task.json')]
    source_schemas = Counter(); result_shapes = defaultdict(set)
    for row in model:
        context = row['context']; body = row['request']
        lists = [r for r in mcp if r['context'].get('task_id') == context['task_id'] and r['request'].get('method') == 'tools/list']
        by_name = {r['domain'] + '_' + t['name']: t for r in lists
                   for t in json.loads(r['response_raw'])['result']['tools']}
        need(set(by_name) == {t['name'] for t in body['tools']}, 'Discovered and sent tools differ')
        for tool in body['tools']:
            original = by_name[tool['name']]
            schema = dict(original['inputSchema'])
            if context['framework'] == 'spring-ai': schema.pop('additionalProperties')
            need(schema == tool['input_schema'] and original['description'] == tool['description'], 'Native conversion does not follow actual server response')
            source_schemas[context['framework']] += 1
        results = parts(body, 'tool_result')
        if results:
            content = results[0]['content']
            text = content if isinstance(content, str) else ''.join(p.get('text', '') for p in content)
            result = json.loads(text)
            result_shapes[context['framework']].add('MCP envelope' if 'structuredContent' in result else 'structured value')
    summaries = []
    for row in checked['summary']:
        fw, mid = row['framework'], row['model']
        rates = next(m['rates'] for m in run['config']['models'] if m['id'] == mid)
        u = row['on_usage']
        # Price exactly the observed on-condition requests as if all input tokens
        # were charged at the ordinary rate, retaining that condition's output.
        input_discount = (Decimal(u['cache_read_input_tokens']) * (Decimal(rates['input_tokens']) - Decimal(rates['cache_read_input_tokens']))
            - Decimal(u['cache_creation_input_tokens']) * (Decimal(rates['cache_creation_input_tokens']) - Decimal(rates['input_tokens']))) / Decimal(1000000)
        observed_difference = Decimal(row['off_usd']) - Decimal(row['on_usd'])
        residual = observed_difference - input_discount
        selected = sorted([r for r in model if r['context']['framework'] == fw and r['context']['model'] == mid and r['context']['arm'] == 'on'], key=lambda r: r['started'])
        events = Counter('write' if r['response']['usage']['cache_creation_input_tokens'] else 'read' if r['response']['usage']['cache_read_input_tokens'] else 'uncached' for r in selected)
        cold = []; restart = []
        for b in range(3):
            batch = [r for r in selected if r['context']['block'] == b]
            cold.append(batch[0]['response']['usage'])
            restarted = [r for r in batch if r['context']['worker'] == 1]
            restart.append(restarted[0]['response']['usage'])
        task_pairs = defaultdict(dict)
        for task in tasks:
            if task['framework'] == fw and task['model'] == mid:
                task_pairs[(task['block'], task['pair'])][task['arm']] = task['elapsed_ms']
        paired = [p['on'] - p['off'] for p in task_pairs.values()]
        summaries.append({**row, 'cache_request_events': dict(events),
            'cold_first_requests': cold, 'first_requests_after_restart': restart,
            'marked_prefix_lengths': sorted({r['response']['usage']['cache_read_input_tokens'] or r['response']['usage']['cache_creation_input_tokens'] for r in selected}),
            'input_cache_discount_usd_for_observed_on_requests': str(input_discount),
            'observed_total_charge_difference_usd': str(observed_difference),
            'remaining_difference_from_other_input_and_output_usd': str(residual),
            'median_paired_on_minus_off_ms': statistics.median(paired),
            'on_faster_task_pairs': sum(x < 0 for x in paired), 'paired_tasks': len(paired),
            'block_mean_task_ms': [{ 'block': b, **{arm: statistics.mean(t['elapsed_ms'] for t in tasks if t['framework'] == fw and t['model'] == mid and t['block'] == b and t['arm'] == arm) for arm in ['off', 'on']}} for b in range(3)]})
    report = {'passed': True, 'review_type': 'Additional analysis by the writing agent; not an independent reviewer',
        'live_run': str(directory), 'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'native_schema_checks': dict(source_schemas), 'tool_result_shapes': {k: sorted(v) for k, v in result_shapes.items()},
        'summary': summaries,
        'judgment': 'Use within-framework observed charges only. Native output is not a controlled framework ranking. Timing describes this serial local test.',
        'remaining_limits': checked['limits']}
    (directory / 'adversarial-analysis.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'summary'}, indent=2))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(); parser.add_argument('--run', type=Path, required=True)
    review(parser.parse_args().run.resolve())
