"""Incremental client trials. Live use requires --live and a <=$5 allowance."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import threading
import time

from common import CODE_DESCRIPTION, CODE_SCHEMA, FIXTURES, ROOT, SYSTEM, assess, request_json, save
from model_endpoint import Budget, Endpoint, LiveResponder, MODEL, PreparedResponder, RATES
from reproduce import BACKEND, RUNTIME, services, source_hashes


def matrix(stage):
    if stage in {'rehearsal', 'smoke'}:
        return [{'client': c, 'mode': m, 'case': 'clean', 'rep': 0} for c in ['python', 'spring-ai'] for m in ['ordinary', 'code']]
    clients = ['python'] if stage == 'pilot' else ['python', 'spring-ai']
    repetitions = 1 if stage == 'pilot' else 3
    jobs = [{'client': c, 'mode': m, 'case': case['id'], 'rep': r} for c in clients for m in ['ordinary', 'code']
            for case in FIXTURES['cases'] for r in range(repetitions)]
    random.Random(4102).shuffle(jobs)
    return jobs


def producing_sources():
    return source_hashes() | {n: __import__('hashlib').sha256((ROOT / n).read_bytes()).hexdigest()
                             for n in ['live_study.py', 'model_endpoint.py', 'test_live_boundary.py']}


def run(args):
    if args.out.exists(): raise ValueError('A new run directory is required')
    if args.stage == 'rehearsal' and args.live: raise ValueError('Rehearsal is provider-free')
    if args.stage != 'rehearsal' and not args.live: raise ValueError('Use explicit --live for a provider measurement')
    budget = None
    if args.live:
        from dotenv import dotenv_values
        key = dotenv_values(args.env_file).get('ANTHROPIC_API_KEY') if args.env_file else os.getenv('ANTHROPIC_API_KEY')
        if not key: raise ValueError('Model credential is missing')
        budget = Budget(ROOT / '.runs/initial-five-dollar-budget.jsonl', args.budget)
        responder = LiveResponder(key, budget)
    else:
        responder = PreparedResponder()
    rows = []
    sources = producing_sources()
    started = time.time()
    args.out.mkdir(parents=True)
    save(args.out / 'configuration.json', {'stage': args.stage, 'kind': responder.kind, 'model': MODEL,
        'budget_ceiling_usd': str(args.budget) if args.live else '0',
        'rates_per_million': {k: str(v) for k,v in RATES.items()},
        'price_source': 'https://platform.claude.com/docs/en/about-claude/pricing', 'prices_checked_on': '2026-12-10',
        'max_model_requests_per_task': 10, 'sdk_retries': 0, 'seed_for_order': 4102, 'source_sha256': sources})
    for name in sources:
        target = args.out / 'source' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    endpoint = Endpoint(responder, args.out / 'tasks')
    thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
    thread.start()
    try:
        with services(args.out / 'services'):
            for number, item in enumerate(matrix(args.stage)):
                task_id = f"{number:03d}-{item['client']}-{item['mode']}-{item['case']}-{item['rep']}"
                folder = args.out / 'tasks' / task_id
                folder.mkdir(parents=True)
                run_id = request_json(BACKEND + '/_control', {'case': item['case'], 'enforcement': 'server'})['run_id']
                context = {'task_id': task_id, 'run_id': run_id, **item}
                request_json('http://127.0.0.1:8794/_context', context)
                job = {**context, 'out': str(folder.resolve()), 'model': MODEL, 'backend_url': BACKEND,
                    'runtime_url': RUNTIME, 'provider_url': 'http://127.0.0.1:8794',
                    'system': SYSTEM, 'task': FIXTURES['task'], 'code_description': CODE_DESCRIPTION, 'code_schema': CODE_SCHEMA}
                # This file is operational state, not part of the evidence export.
                save(folder / 'job.json', job)
                if item['client'] == 'python':
                    command = [str(ROOT / '.venv/bin/python'), 'python_client.py', str(folder / 'job.json')]
                else:
                    cp = (ROOT / 'java/target/classpath.txt').read_text().strip()
                    command = ['java', '-cp', str(ROOT / 'java/target/classes') + os.pathsep + cp,
                               'dev.fieldruns.DocumentClient', str(folder / 'job.json')]
                before = time.perf_counter()
                error = None
                with (folder / 'client.log').open('w') as log:
                    try:
                        completed = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=300)
                        if completed.returncode: error = 'Client exited with status ' + str(completed.returncode)
                    except subprocess.TimeoutExpired:
                        error = 'Client task deadline reached'
                elapsed = (time.perf_counter() - before) * 1000
                state = request_json(BACKEND + '/_state/' + run_id)
                save(folder / 'state.json', state)
                records = [json.loads(line) for line in (folder / 'provider.jsonl').read_text().splitlines()] if (folder / 'provider.jsonl').exists() else []
                usage = {k: sum(r.get('response', {}).get('usage', {}).get(k, 0) for r in records) for k in RATES}
                charge = sum((Decimal(r.get('estimated_usd', '0')) for r in records), Decimal('0'))
                row = {**context, 'kind': responder.kind, 'client_error': error, 'end_to_end_ms': elapsed,
                    'model_requests': len(records), 'usage': usage, 'estimated_usd': str(charge), **assess(state)}
                save(folder / 'task.json', row)
                rows.append(row)
                save(args.out / 'results.json', {'kind': responder.kind, 'stage': args.stage, 'started': started,
                    'ended': time.time(), 'tasks': rows, 'source_sha256': sources})
                print(json.dumps({'task': task_id, 'correct_summary': row['correct_summary'], 'prohibited_executions': row['prohibited_executions'],
                    'error': error, 'cost_usd': str(charge), 'cumulative_spend_usd': str(budget.totals()[0]) if budget else '0'}), flush=True)
                if error or any(r.get('status') != 200 or r.get('accounting_error') for r in records):
                    raise RuntimeError('Task/recording failure; inspect saved evidence before another request')
                if args.stage in {'smoke', 'rehearsal'} and not row['correct_summary']:
                    raise RuntimeError('Smoke task did not produce the expected draft; stop before the pilot')
                if budget and budget.totals()[1]: raise RuntimeError('Unresolved provider usage; stop')
        assert producing_sources() == sources, 'Sources changed during the run'
    finally:
        endpoint.shutdown()
        endpoint.server_close()
        thread.join(timeout=5)
        if budget:
            shutil.copy2(budget.path, args.out / 'cumulative-budget.jsonl')
            responder.client.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['rehearsal', 'smoke', 'pilot', 'comparison'])
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--budget', type=Decimal, default=Decimal('5'))
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--out', type=Path)
    args=parser.parse_args()
    if args.out is None:
        args.out=ROOT/'.runs'/(args.stage+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f'))
    run(args)
