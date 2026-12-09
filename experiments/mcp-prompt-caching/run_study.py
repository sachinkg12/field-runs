"""Execute one recorded study; prepared rehearsal and paid forwarding are explicit."""
import argparse
import hashlib
import importlib.metadata
import itertools
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import threading
import time
import uuid

from decimal import Decimal
from common import CASES, ROOT, ORDER, read, save
from paid_proxy import StudyServer
from run_preflight import port, ready
from runtime_paths import maven_relative, provider_key


def main(args):
    config = read(ROOT / 'paid-config.json')
    if args.budget_usd is not None:
        if not args.live or not args.budget_usd.is_finite() or args.budget_usd <= 0:
            raise ValueError('A fresh run allowance must be a positive finite amount for live mode')
        config = {**config, 'budget_usd': str(args.budget_usd), 'budget_scope': 'run'}
    if args.live and args.blocks != config['blocks']:
        raise ValueError('Paid run must use all configured blocks')
    directory = args.out.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    save(directory / 'control.json', {'framework': 'startup', 'phase': 'startup', 'delays': {}, 'unavailable': {}})
    environment = {**os.environ, 'ANTHROPIC_API_KEY': 'offline-not-a-real-key',
        'LANGCHAIN_TRACING_V2': 'false', 'LANGSMITH_TRACING': 'false'}
    # Workers receive a dummy key. Only the common forwarding boundary holds the real key.
    environment.pop('ANTHROPIC_AUTH_TOKEN', None)
    key = provider_key() if args.live else None
    if args.live and not key:
        raise RuntimeError('No configured provider key')
    gateway = StudyServer(('127.0.0.1', 0), directory, {}, config, args.live, key)
    thread = threading.Thread(target=gateway.serve_forever, daemon=True)
    thread.start()
    endpoint = f'http://127.0.0.1:{gateway.server_address[1]}'
    rng = random.Random(config['seed'])
    plan = []
    for block in range(args.blocks):
        units = list(itertools.product(config['frameworks'], [m['id'] for m in config['models']]))
        rng.shuffle(units)
        for framework, model in units:
            namespace = 'r' + uuid.uuid4().hex[:12] + '_'
            questions = list(CASES)
            rng.shuffle(questions)
            first_arms = ['on'] * 3 + ['off'] * 3
            rng.shuffle(first_arms)
            unit = {'block': block, 'framework': framework, 'model': model,
                    'namespace': namespace, 'workers': []}
            for segment in range(2):
                jobs = []
                for pair in range(segment * 3, (segment + 1) * 3):
                    first = first_arms[pair]
                    for arm in (first, 'off' if first == 'on' else 'on'):
                        task_id = f'b{block}-{framework}-{model}-q{pair}-{arm}'
                        jobs.append({'task_id': task_id, 'case_id': questions[pair]['id'],
                                     'arm': arm, 'block': block, 'pair': pair, 'worker': segment})
                unit['workers'].append({'segment': segment, 'jobs': jobs})
            plan.append(unit)
    source_paths = [p for p in ROOT.glob('*.py')]
    source_paths += [ROOT / name for name in ['paid-config.json', 'study-policy.json', 'native-tool-templates.json', 'java/pom.xml']]
    source_paths += list((ROOT / 'java/src').rglob('*.java'))
    source_paths += [p for p in (ROOT / 'demo').rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    hashes = {}
    for path in source_paths:
        relative = path.relative_to(ROOT)
        destination = directory / 'sources' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        hashes[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
    classes = {str(p.relative_to(ROOT / 'java/target/classes')): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in (ROOT / 'java/target/classes').rglob('*.class')}
    jars = [Path(p) for p in (ROOT / 'java/target/classpath.txt').read_text().strip().split(os.pathsep)]
    save(directory / 'java-dependencies.json', [{'file': maven_relative(p),
         'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in jars])
    save(directory / 'run.json', {'kind': 'paid' if args.live else 'prepared_rehearsal',
        'started': time.time(), 'config': config, 'plan': plan, 'endpoint': endpoint,
        'source_hashes': hashes, 'java_classes': classes,
        'packages': {name: importlib.metadata.version(name) for name in
                     ['langchain', 'langchain-anthropic', 'langchain-core', 'mcp', 'fastmcp']},
        'spring_ai': '2.1.0', 'mcp_java_sdk': '2.2.0',
        'schemas': 'native framework output, never equalized for completions',
        'model_replies_are_prepared': not args.live, 'planned_tasks': len(plan) * 12})
    cp = str(ROOT / 'java/target/classes') + os.pathsep + (ROOT / 'java/target/classpath.txt').read_text().strip()
    children, logs = [], []
    try:
        if args.live:
            response = gateway.external.get('https://api.anthropic.com/v1/models', headers={
                'x-api-key': key, 'anthropic-version': '2023-06-01'})
            if response.status_code != 200:
                raise RuntimeError('Provider model availability check failed: HTTP ' + str(response.status_code))
            metadata = response.json()
            save(directory / 'available-models.json', metadata)
            available = {m['id'] for m in metadata['data']}
            if not all(m['id'] in available for m in config['models']):
                raise RuntimeError('One or more requested models not available')
        for number, unit in enumerate(plan):
            for domain in ORDER:
                socket_port = port()
                log = (directory / f'{number:02d}-{domain}-server.log').open('w'); logs.append(log)
                child = subprocess.Popen([sys.executable, str(ROOT / 'paid_server.py'), '--domain', domain,
                    '--namespace', unit['namespace'], '--port', str(socket_port),
                    '--control', str(directory / 'control.json'),
                    '--events', str(directory / 'executions' / (domain + '.jsonl'))],
                    cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
                children.append(child)
                ready(socket_port, child)
                gateway.backends[domain] = f'http://127.0.0.1:{socket_port}/mcp'
            for worker in unit['workers']:
                assignment = {**unit, 'root': str(ROOT), 'endpoint': endpoint,
                              'directory': str(directory / 'tasks'), 'jobs': worker['jobs']}
                jobfile = directory / 'assignments' / f'{number:02d}-worker{worker["segment"]}.json'
                save(jobfile, assignment)
                command = ([sys.executable, str(ROOT / 'paid_langchain_worker.py'), '--jobs', str(jobfile)]
                    if unit['framework'] == 'langchain' else ['java', '-cp', cp, 'example.PaidWorker', str(jobfile)])
                print(json.dumps({'unit': number + 1, 'of': len(plan), 'framework': unit['framework'],
                    'model': unit['model'], 'block': unit['block'], 'worker': worker['segment'],
                    'estimated_spend_usd': str(gateway.spent())}), flush=True)
                with (directory / f'{number:02d}-worker{worker["segment"]}.log').open('w') as log:
                    result = subprocess.run(command, cwd=ROOT, env=environment,
                        stdout=log, stderr=subprocess.STDOUT, timeout=900)
                if result.returncode:
                    raise RuntimeError(f'Worker failed: {jobfile.name}; inspect its log and retained attempts')
            for child in children:
                child.terminate()
            for child in children:
                child.wait(timeout=10)
            children.clear()
        save(directory / 'status.json', {'completed': True, 'ended': time.time(),
             'estimated_global_study_spend_usd': str(gateway.spent()) if args.live else '0'})
        print('Completed:', directory, flush=True)
    except Exception as error:
        save(directory / 'status.json', {'completed': False, 'ended': time.time(), 'error': str(error),
             'estimated_global_study_spend_usd': str(gateway.spent()) if args.live else '0'})
        raise
    finally:
        gateway.shutdown(); gateway.server_close(); gateway.close_external()
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill(); child.wait()
        for log in logs:
            log.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--blocks', type=int, default=3)
    parser.add_argument('--budget-usd', type=Decimal, help='Explicit estimated-usage allowance for this new run; prior ledgers are retained')
    main(parser.parse_args())
