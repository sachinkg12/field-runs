"""Execute candidate source only in disposable, network-disabled containers."""
from pathlib import Path
import json
import os
import subprocess
import tempfile
import threading
import uuid

ROOT = Path(__file__).resolve().parents[1]
PYTHON_IMAGE = 'python@sha256:adafcc17694d715c905b4c7bebd96907a1fd5cf183395f0ebc4d3428bd22d92d'
JAVA_IMAGE = 'eclipse-temurin@sha256:83435ddf44f8299b65d24d1471d884fb31047559708e4013246d9159b75f4ed0'


class ContainerRunner:
    def __init__(self):
        self.run_group = os.environ.get('FIELDRUNS_RUN_GROUP', uuid.uuid4().hex)

    def run(self, repository, image, command, stdin):
        with tempfile.TemporaryDirectory(prefix='verify-', dir=ROOT / '.runs') as temp:
            source = Path(temp)
            source.chmod(0o755)
            for name, content in repository.snapshot().items():
                if Path(name).is_absolute() or '..' in Path(name).parts:
                    raise ValueError('Repository snapshot contains an unsafe path')
                p = source / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content)
                p.chmod(0o644)
            if any(',' in str(p) for p in [source, ROOT / 'verification']):
                raise ValueError('Container mount paths cannot contain commas')
            name = 'fieldruns-verify-' + uuid.uuid4().hex
            argv = ['docker', 'run', '--pull=never', '--name', name, '--rm', '-i',
                    '--label', 'fieldruns.run=' + self.run_group,
                    '--network=none', '--read-only', '--cap-drop=ALL',
                    '--security-opt=no-new-privileges', '--user=65534:65534',
                    '--memory=512m', '--cpus=1', '--pids-limit=64', '--log-driver=none',
                    '--tmpfs', '/tmp:rw,noexec,nosuid,size=64m',
                    '--tmpfs', '/work:rw,nosuid,size=64m',
                    '--mount', f'type=bind,source={source},target=/src,readonly',
                    '--mount', f'type=bind,source={ROOT / "verification"},target=/checks,readonly',
                    image, *command]
            process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE)
            output, diagnostics = bytearray(), bytearray()
            overflow = threading.Event()
            def read_output(pipe, target):
                while chunk := pipe.read(4096):
                    if len(target) + len(chunk) > 131072:
                        overflow.set()
                        process.kill()
                        return
                    target.extend(chunk)
            readers = [threading.Thread(target=read_output, args=(pipe, target), daemon=True)
                       for pipe, target in [(process.stdout, output), (process.stderr, diagnostics)]]
            for reader in readers: reader.start()
            try:
                process.stdin.write(stdin.encode())
                process.stdin.close()
                process.wait(timeout=45)
                for reader in readers: reader.join(timeout=5)
                if any(reader.is_alive() for reader in readers) or overflow.is_set():
                    return {'passed': False, 'error': 'Container output limit exceeded'}
                return {'passed': process.returncode == 0, 'output': output.decode(errors='replace'),
                        'diagnostics': diagnostics.decode(errors='replace')}
            except (subprocess.TimeoutExpired, BrokenPipeError):
                process.kill()
                process.wait()
                return {'passed': False, 'error': 'Container deadline or input failure'}
            finally:
                subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
                for reader in readers: reader.join(timeout=2)
                process.stdout.close()
                process.stderr.close()


class PythonVerifier:
    name = 'python-contracts'
    def __init__(self, runner):
        self.runner = runner

    def verify(self, repository):
        docs = ['doc-' + str(i) for i in range(13)]
        cases, expected = [], {}
        def add(identity, component, arguments, value=None, error=None, **extra):
            cases.append({'id': identity, 'component': component, 'arguments': arguments, **extra})
            expected[identity] = {'id': identity, **({'error': error} if error else {'value': value})}
        add('legacy', 'document-search', {}, docs)
        for size, offset in [(1, 0), (4, 4), (5, 10), (10, 13)]:
            end = min(offset + size, 13)
            add(f'page-{size}-{offset}', 'document-search', {'page_size': size, 'cursor': str(offset)},
                {'items': docs[offset:end], 'next_cursor': str(end) if end < 13 else None})
        for index, arguments in enumerate([
            {'page_size': 0}, {'page_size': 11}, {'page_size': True}, {'page_size': 1.5},
            {'page_size': 2, 'cursor': '-1'}, {'page_size': 2, 'cursor': '14'},
            {'page_size': 2, 'cursor': 'invalid'}, {'page_size': 2, 'cursor': True},
            {'cursor': '1'},
        ]):
            add('invalid-' + str(index), 'document-search', arguments, error='ValueError')
        for size, count in [(1, 0), (1, 5), (4, 13), (10, 13)]:
            values = ['value-' + str(i) for i in range(count)]
            add(f'collect-{size}-{count}', 'python-client', {}, values, documents=values, page_size=size)
        add('cycle', 'python-client', {}, error='ValueError', documents=['a', 'b'], page_size=1, cycle=True)
        result = self.runner.run(repository, PYTHON_IMAGE,
                                 ['python', '-I', '/checks/python_driver.py'], json.dumps(cases))
        try:
            actual = json.loads(result.get('output', ''))
            if not isinstance(actual, list) or len(actual) != len(cases):
                raise ValueError('Wrong number of results')
            observed = {x['id']: x for x in actual}
            checks = [{'id': c['id'], 'component': c['component'],
                       'passed': observed.get(c['id']) == expected[c['id']]} for c in cases]
        except (ValueError, KeyError, TypeError):
            checks = [{'id': 'python-execution', 'component': s, 'passed': False}
                      for s in ['document-search', 'python-client']]
        return {'verifier': self.name, 'passed': result['passed'] and all(x['passed'] for x in checks),
                'execution_passed': result['passed'],
                'checks': checks, 'execution_error': result.get('error'), 'image': PYTHON_IMAGE,
                'diagnostic': (result.get('diagnostics', '') + result.get('output', ''))[:6000]
                              if not all(x['passed'] for x in checks) else '',
                'container_diagnostics': result.get('diagnostics', '')[:2000]}


class JavaVerifier:
    name = 'java-contracts'
    def __init__(self, runner):
        self.runner = runner

    def verify(self, repository):
        cases = [(0, 1, False), (5, 1, False), (13, 4, False), (13, 10, False), (2, 1, True)]
        expected = [('error:IllegalStateException' if cycle else
                     'value:' + '|'.join('item-' + str(i) for i in range(count)))
                    for count, size, cycle in cases]
        stdin = ''.join(f'{n},{s},{str(c).lower()}\n' for n, s, c in cases)
        result = self.runner.run(repository, JAVA_IMAGE, ['sh', '/checks/run-java.sh'], stdin)
        observed = result.get('output', '').splitlines()
        checks = [{'id': 'java-collect-' + str(i), 'component': 'java-client',
                   'passed': i < len(observed) and observed[i] == value}
                  for i, value in enumerate(expected)]
        passed = result['passed'] and len(observed) == len(expected) and all(x['passed'] for x in checks)
        return {'verifier': self.name, 'passed': passed, 'checks': checks,
                'execution_passed': result['passed'],
                'execution_error': result.get('error'), 'image': JAVA_IMAGE,
                'diagnostic': (result.get('diagnostics', '') + result.get('output', ''))[:6000] if not passed else '',
                'container_diagnostics': result.get('diagnostics', '')[:2000]}
