"""Shared fictional contracts and recording helpers; no provider access."""
import hashlib
import json
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parent
CASES = json.loads((ROOT / 'demo/fixtures/acceptance-cases.json').read_text())
ORDER = ['release', 'build', 'docs']
MODEL = 'claude-sonnet-5-5'
SYSTEM = 'Read the requested project record using a tool. Return only JSON with project, record_id and data from the actual tool result.'


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n')


def event(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
        handle.write(json.dumps({'time': time.time(), **value}) + '\n')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def expected(case):
    return {k: case['arguments'][k] for k in ('project', 'record_id')} | {'data': case['data']}


def catalog_summary(tools):
    clean = [{k: v for k, v in t.items() if k != 'cache_control'} for t in tools]
    return {'count': len(tools), 'names': [t['name'] for t in tools],
            'fingerprint': fingerprint(tools), 'without_marker_fingerprint': fingerprint(clean),
            'markers': [{'index': i, 'name': t['name'], 'value': t['cache_control']}
                        for i, t in enumerate(tools) if 'cache_control' in t]}
