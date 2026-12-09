"""Run real local MCP discovery/tool calls and synthetic model replies, never paid calls."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import threading
import time

from common import ROOT, ORDER, read, save
from local_endpoint import CaptureServer


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def ready(number, child):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError('Local MCP server exited during startup')
        try:
            with socket.create_connection(('127.0.0.1', number), timeout=.3):
                return
        except OSError:
            time.sleep(.1)
    raise RuntimeError('Local MCP server did not become ready')


def main(args):
    directory = args.out.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    save(directory / 'control.json', {'framework': 'startup', 'phase': 'startup', 'delays': {}, 'unavailable': {}})
    environment = {**os.environ, 'ANTHROPIC_API_KEY': 'offline-not-a-real-key',
                   'LANGCHAIN_TRACING_V2': 'false', 'LANGSMITH_TRACING': 'false'}
    children, logs = [], []
    gateway = None
    started = time.time()
    try:
        backends = {}
        for domain in ORDER:
            number = port()
            log = (directory / (domain + '-server.log')).open('w'); logs.append(log)
            child = subprocess.Popen([sys.executable, str(ROOT / 'mcp_server.py'), '--domain', domain,
                '--port', str(number), '--control', str(directory / 'control.json'),
                '--events', str(directory / 'executions' / (domain + '.jsonl'))],
                cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
            children.append(child)
            ready(number, child)
            backends[domain] = f'http://127.0.0.1:{number}/mcp'
        gateway = CaptureServer(('127.0.0.1', 0), directory, backends)
        thread = threading.Thread(target=gateway.serve_forever, daemon=True); thread.start()
        endpoint = f'http://127.0.0.1:{gateway.server_address[1]}'
        source_paths = [ROOT / name for name in ['common.py', 'mcp_server.py', 'local_endpoint.py',
                        'langchain_driver.py', 'run_preflight.py', 'java/pom.xml',
                        'java/src/main/java/example/Preflight.java']]
        source_paths += [p for p in (ROOT / 'demo').rglob('*') if p.is_file() and '__pycache__' not in p.parts]
        hashes = {}
        for path in source_paths:
            relative = path.relative_to(ROOT)
            destination = directory / 'sources' / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            hashes[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
        jars = [Path(p) for p in (ROOT / 'java/target/classpath.txt').read_text().strip().split(os.pathsep)]
        from runtime_paths import maven_relative
        dependencies = [{'file': maven_relative(p),
                         'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in jars]
        save(directory / 'java-dependencies.json', dependencies)
        save(directory / 'run.json', {'kind': 'free_preflight', 'started': started,
             'endpoint': endpoint, 'backends': backends, 'model_replies_are_prepared': True,
             'real_provider_calls': 0, 'usage_values_are_measurements': False,
             'packages': {name: importlib.metadata.version(name) for name in
                          ['langchain', 'langchain-anthropic', 'langchain-core', 'mcp', 'fastmcp']},
             'spring_ai': '2.1.0', 'mcp_java_sdk': '2.2.0', 'python': sys.version,
             'source_hashes': hashes,
             'java_class_sha256': hashlib.sha256((ROOT / 'java/target/classes/example/Preflight.class').read_bytes()).hexdigest()})
        cp = str(ROOT / 'java/target/classes') + os.pathsep + (ROOT / 'java/target/classpath.txt').read_text().strip()
        for mode in ('discovery', 'requests', 'failure'):
            for framework in ('langchain', 'spring-ai'):
                output = directory / (framework + '-' + mode + '.json')
                if framework == 'langchain':
                    command = [sys.executable, str(ROOT / 'langchain_driver.py'), '--endpoint', endpoint,
                               '--mode', mode, '--out', str(output)]
                else:
                    command = ['java', '-cp', cp, 'example.Preflight', endpoint, mode, str(ROOT), str(output)]
                print('Running', framework, mode, flush=True)
                with (directory / (framework + '-' + mode + '.log')).open('w') as log:
                    result = subprocess.run(command, env=environment, cwd=ROOT, stdout=log,
                                            stderr=subprocess.STDOUT, timeout=90)
                if result.returncode != 0:
                    raise RuntimeError(framework + ' ' + mode + ' failed; inspect its log')
        save(directory / 'status.json', {'completed': True, 'real_provider_calls': 0,
             'model_replies_are_prepared': True, 'ended': time.time()})
        print('Completed local checks:', directory, flush=True)
    except Exception as error:
        save(directory / 'status.json', {'completed': False, 'error': str(error), 'real_provider_calls': 0})
        raise
    finally:
        if gateway:
            gateway.shutdown(); gateway.server_close()
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill(); child.wait()
        for handle in logs:
            handle.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args())
