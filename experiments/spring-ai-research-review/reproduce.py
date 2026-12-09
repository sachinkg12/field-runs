#!/usr/bin/env python3
"""Build real Spring AI Agent code or check its isolated two-service demo."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.request import urlopen
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent


def environment():
    values = dict(os.environ)
    for key in ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'):
        values.pop(key, None)
    values['STUDIO_MODEL_MODE'] = 'demo'
    return values


def record(name, report):
    target = ROOT / '.runs' / (name + '.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return report


def summarize():
    suites = []
    for path in sorted(ROOT.glob('*/target/surefire-reports/TEST-*.xml')):
        suite = ET.parse(path).getroot()
        suites.append({
            'suite': suite.attrib['name'],
            **{key:int(suite.attrib.get(key, 0)) for key in ('tests','failures','errors','skipped')},
        })
    if not suites:
        raise RuntimeError('No test results found. Run verify first.')
    totals = {key:sum(s[key] for s in suites) for key in ('tests','failures','errors','skipped')}
    if totals['failures'] or totals['errors']:
        raise RuntimeError('The JUnit results include failures or errors')
    report = {'kind':'local software verification', 'model_mode':'demo', 'junit':totals,
              'suite_count':len(suites), 'suites':suites,
              'limit':'Prepared model replies exercise the real Spring API, not live model quality.'}
    log = ROOT / '.runs/build.log'
    if log.exists():
        match = re.search(r'Ran (\d+) tests?', log.read_text())
        if match: report['python_tests'] = int(match.group(1))
    return record('verify', report)


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def ready(url, processes):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise RuntimeError('A local service exited; inspect its .runs HTTP log')
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200: return
        except OSError:
            pass
        time.sleep(.15)
    raise RuntimeError('A local service did not become ready')


def http_check():
    studio_port, research_port = port(), port()
    while research_port == studio_port: research_port = port()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory = ROOT / '.runs' / ('http-' + stamp)
    directory.mkdir(parents=True)
    base = f'http://127.0.0.1:{studio_port}'
    research = f'http://127.0.0.1:{research_port}'
    env = {**environment(), 'STUDIO_PORT':str(studio_port), 'RESEARCH_PORT':str(research_port),
           'STUDIO_RESEARCH_URL':research, 'RESEARCH_PUBLIC_URL':research,
           'STUDIO_DATA_DIRECTORY':str(directory/'state'), 'STUDIO_TEST_URL':base}
    processes, logs = [], []
    try:
        for module in ('research-server','studio-server'):
            jar = ROOT / module / 'target' / f'{module}-0.1.0-SNAPSHOT.jar'
            if not jar.exists(): raise RuntimeError('Run verify before the HTTP check')
            log = (directory/(module+'.log')).open('w'); logs.append(log)
            processes.append(subprocess.Popen(['java','-jar',str(jar)],cwd=ROOT,env=env,
                stdout=log,stderr=subprocess.STDOUT))
        ready(research+'/.well-known/agent-card.json', processes)
        ready(base+'/api/config', processes)
        subprocess.run([sys.executable,'scripts/smoke.py'],cwd=ROOT,env=env,check=True,timeout=180)
        result = json.loads((ROOT/'docs/verification.json').read_text())['http']
        return record('http', {'kind':'isolated local HTTP check','model_mode':'demo',
            'scenarios':result['scenarios'],'scenario_count':len(result['scenarios']),
            'limit':'No model-provider calls; timing is local fixture execution.'})
    finally:
        for process in processes:
            if process.poll() is None: process.terminate()
        for process in processes:
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: process.kill();process.wait()
        for log in logs: log.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['recorded','verify','summarize','http'])
    args=parser.parse_args()
    if args.mode=='recorded':
        report={'kind':'historical verification summaries; not a fresh run',
                'files':sorted(p.name for p in (ROOT/'results/reference').glob('*.json')),
                'limit':'Included records verify local software with prepared model replies; they are not hosted-model measurements.'}
        if not report['files']: raise RuntimeError('No verification records included')
        for path in (ROOT/'results/reference').glob('*.json'): json.loads(path.read_text())
        record('recorded',report)
    elif args.mode=='http': http_check()
    else:
        if args.mode=='verify':
            path=ROOT/'.runs/build.log';path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('w') as log:
                result=subprocess.run(['bash','scripts/build.sh'],cwd=ROOT,env=environment(),
                    stdout=log,stderr=subprocess.STDOUT)
            if result.returncode:
                print(path.read_text()[-6000:]);raise SystemExit(result.returncode)
        summarize()


if __name__=='__main__': main()
