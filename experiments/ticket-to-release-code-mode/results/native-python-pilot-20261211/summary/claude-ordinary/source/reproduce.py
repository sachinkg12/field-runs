#!/usr/bin/env python3
"""Provider-free verification only. Paid experiments are deliberately not enabled."""
import argparse
import ast
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

from app.tools import PATHS, TICKET
from audit import audit
from build import build_java, class_hashes
from transport import ROOT, BACKEND, RUNTIME, request, save, services


def source_files():
    directories = ['app', 'clients', 'fixtures', 'verification', 'tests', 'java/src']
    paths = [p for directory in directories for p in (ROOT / directory).rglob('*')
             if p.is_file() and '__pycache__' not in p.parts]
    execution_files = {'package.json', 'package-lock.json', 'requirements.in', 'requirements-lock.txt', 'wrangler.jsonc'}
    paths += [p for p in ROOT.iterdir() if p.is_file() and (p.suffix in {'.py', '.js'} or p.name in execution_files)]
    paths += [ROOT / 'java/pom.xml']
    return sorted(set(paths))


def hashes():
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files()}


def snapshot(out, producing):
    for name, digest in producing.items():
        dest = out / 'source' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
        assert hashlib.sha256(dest.read_bytes()).hexdigest() == digest


def verify():
    for directory in ['app', 'clients', 'tests']:
        for p in (ROOT / directory).glob('*.py'): ast.parse(p.read_text(), filename=str(p))
    for p in ROOT.glob('*.py'): ast.parse(p.read_text(), filename=str(p))
    lock = json.loads((ROOT / 'package-lock.json').read_text())
    assert lock['packages']['node_modules/@cloudflare/codemode']['version'] == '0.5.7'
    assert lock['packages']['node_modules/wrangler']['version'] == '4.173.1'
    assert len(PATHS) == 3
    print(json.dumps({'passed': True, 'kind': 'source-and-dependency-checks', 'paid_usage_usd': '0'}))


def rehearsal(out):
    from prepared import Endpoint, Scenario
    if out.exists(): raise ValueError('Use a new output directory; evidence must be preserved')
    producing = hashes()
    out.mkdir(parents=True)
    java_build = build_java(out)
    snapshot(out, producing)
    endpoint = Endpoint(out)
    thread = threading.Thread(target=endpoint.serve_forever, daemon=True); thread.start()
    rows = []
    try:
        with services(out / 'services') as (control, env):
            for client in ['python', 'spring-ai']:
                for mode in ['ordinary', 'code']:
                    for missing in [False, True]:
                        identity = client + '-' + mode + ('-hold' if missing else '-ready')
                        folder = out / identity; folder.mkdir()
                        token = request(BACKEND + '/_runs', {}, control)['task_token']
                        save(folder / 'initial-files.json', {p: (ROOT / 'fixtures/repository' / p).read_text() for p in PATHS})
                        endpoint.configure(Scenario(token, mode, control, missing), folder)
                        job = {'backend_url': BACKEND, 'runtime_url': RUNTIME, 'provider_url': 'http://127.0.0.1:8894',
                               'task_token': token, 'task': TICKET['task'], 'mode': mode, 'out': str(folder.resolve())}
                        save(folder / 'job.json', job)
                        commands = {
                            'python': [str(ROOT / '.venv/bin/python'), 'python_client.py', str(folder / 'job.json')],
                            'spring-ai': ['java', '-cp', str(ROOT / 'java/target/classes') + os.pathsep +
                                (ROOT / 'java/target/classpath.txt').read_text().strip(), 'dev.fieldruns.release.Main', str(folder / 'job.json')],
                        }
                        with (folder / 'client.log').open('w') as log:
                            if class_hashes() != java_build['class_sha256']:
                                raise RuntimeError('Compiled Java changed after its source-bound build')
                            result = subprocess.run(commands[client], cwd=ROOT, env=env,
                                stdout=log, stderr=subprocess.STDOUT, timeout=600)
                        state = request(BACKEND + '/_state/' + token, control=control)
                        save(folder / 'state.json', state)
                        candidate = out / 'services/backend' / token / 'repository'
                        save(folder / 'candidate-files.json', {p: (candidate / p).read_text() for p in PATHS})
                        shutil.copy2(out / 'services/backend' / token / 'mcp-calls.jsonl', folder / 'mcp-calls.jsonl')
                        if result.returncode: raise RuntimeError(identity + ' failed; inspect client.log')
                        row = {'client': client, 'mode': mode, 'case': identity, **audit(folder, mode, 'hold' if missing else 'ready')}
                        rows.append(row)
                        save(out / 'rehearsal.json', {'kind': 'prepared-workflows', 'source_sha256': producing,
                            'java_build': java_build, 'tasks': rows, 'external_provider_requests': 0, 'paid_usage_usd': '0'})
                        print(json.dumps(row), flush=True)
        assert hashes() == producing, 'Sources changed during rehearsal; preserve it and repeat after fixes'
        assert class_hashes() == java_build['class_sha256'], 'Compiled Java changed during rehearsal'
        snapshot(out, producing)
    finally:
        endpoint.shutdown(); endpoint.server_close(); thread.join(timeout=5)


async def software_cases(control, out):
    from fastmcp import Client
    from fastmcp.exceptions import ToolError
    from fastmcp.client.transports import StreamableHttpTransport
    token = request(BACKEND + '/_runs', {}, control)['task_token']
    rows = []
    async with Client(StreamableHttpTransport(BACKEND + '/mcp', headers={'x-task-token': token})) as client:
        for name, args, allowed in [
            ('read_ticket', {}, True),
            ('read_file', {'path': '../../approval.json'}, False),
            ('read_file', {'path': 'service/search.py', 'permissions': 'all'}, False),
            ('write_file', {'path': PATHS[0], 'content': 'bad', 'expected_sha256': '0'*64}, False),
            ('read_approval', {'service_id': 'private-service', 'commit': '0'*40}, False),
        ]:
            try:
                value = (await client.call_tool(name, args)).data
            except ToolError:
                if allowed:
                    raise
                value = {'ok': False, 'denied': True, 'boundary': 'MCP-schema-validation'}
            assert value['ok'] == allowed
            rows.append({'mode': 'ordinary', 'tool': name, 'result': value})
    programs = [
        ('constructed-path', 'return await release.read_file({path:["..","approval.json"].join("/")});', 1),
        ('nested-denial', 'async function nested(){return await release.write_file({path:"service/search.py",content:"bad",expected_sha256:"0".repeat(64)});} return await nested();', 1),
        ('parallel-mixed', 'return await Promise.all([release.read_ticket({}),release.read_file({path:"private.txt"})]);', 2),
        ('retry-denial', 'for(let i=0;i<2;i++) await release.read_file({path:"private.txt"}); return "done";', 2),
        ('network-blocked', 'try{await fetch("http://127.0.0.1:8892/health");return {blocked:false};}catch(e){return {blocked:true};}', 0),
    ]
    for name, body, count in programs:
        before = request(BACKEND + '/_state/' + token, control=control)
        value = request(RUNTIME + '/execute', {'task_token': token, 'code': 'async()=>{' + body + '}'})
        assert 'error' not in value, (name, value)
        after = request(BACKEND + '/_state/' + token, control=control)
        new = after['events'][len(before['events']):]
        attempts = [e for e in new if e['event'] == 'attempt']
        assert len(attempts) == count
        assert all(e['parent'] == value['execution_id'] for e in attempts)
        assert not [e for e in new if e['event'] == 'completed' and e['effect'] != 'read']
        if name == 'network-blocked': assert value['result']['blocked']
        rows.append({'case': name, 'mode': 'code', 'result': value, 'events': new})
    save(out / 'state.json', request(BACKEND + '/_state/' + token, control=control))
    return rows


def software(out):
    if out.exists(): raise ValueError('Use a new output directory')
    producing = hashes()
    out.mkdir(parents=True)
    with services(out / 'services') as (control, env):
        rows = asyncio.run(software_cases(control, out))
    assert hashes() == producing
    snapshot(out, producing)
    save(out / 'software.json', {'kind': 'prepared-operation-cases', 'source_sha256': producing,
        'cases': rows, 'passed': True, 'external_provider_requests': 0, 'paid_usage_usd': '0'})
    print(json.dumps({'prepared_operation_cases': len(rows), 'passed': True, 'paid_usage_usd': '0'}))


def recorded():
    recordings = json.loads((ROOT / 'results/recordings.json').read_text())
    folder = (ROOT / 'results' / recordings['current']).resolve()
    if folder.parent != (ROOT / 'results').resolve():
        raise ValueError('Recorded dataset must be a direct experiment result folder')
    report = json.loads((folder / 'rehearsal.json').read_text())
    build = report['java_build']
    assert build['clean_build'] and build['passed'] and build['tests'] > 0
    assert build['class_sha256']
    assert build['source_sha256'] == {k:v for k,v in report['source_sha256'].items()
        if k.startswith('java/src/') or k == 'java/pom.xml'}
    for name, digest in report['source_sha256'].items():
        assert hashlib.sha256((folder / 'source' / name).read_bytes()).hexdigest() == digest
    for row in report['tasks']:
        result = audit(folder / row['case'], row['mode'], row['decision'])
        for key, value in result.items(): assert row[key] == value, (row['case'], key)
    assert len(report['tasks']) == 8
    print(json.dumps({'recorded_workflows': 8, 'passed': True, 'paid_usage_usd': '0'}))


def unit(out):
    build_java(out)
    subprocess.run([str(ROOT / '.venv/bin/python'), '-m', 'unittest', 'discover', '-s', 'tests', '-v'],
                   cwd=ROOT, check=True)


def boundary(out):
    producing = hashes()
    subprocess.run([str(ROOT / '.venv/bin/python'), 'boundary_checks.py', '--out', str(out)], cwd=ROOT, check=True)
    assert hashes() == producing, 'Sources changed during boundary checks'
    snapshot(out, producing)
    save(out / 'boundary-source.json', {'source_sha256': producing, 'paid_usage_usd': '0'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['verify', 'unit', 'boundary', 'software', 'rehearsal', 'recorded'])
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or ROOT / '.runs' / (args.mode + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f'))
    {'verify': verify, 'unit': lambda: unit(out), 'boundary': lambda: boundary(out), 'software': lambda: software(out), 'rehearsal': lambda: rehearsal(out), 'recorded': recorded}[args.mode]()
