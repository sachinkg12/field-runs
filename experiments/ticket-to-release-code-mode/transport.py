"""Local test orchestration utilities; no model-provider access."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
BACKEND = 'http://127.0.0.1:8892'
RUNTIME = 'http://127.0.0.1:8893'


def request(url, body=None, control=None, timeout=300):
    data = None if body is None else json.dumps(body).encode()
    headers = {'Content-Type': 'application/json'}
    if control:
        headers['x-control-token'] = control
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=timeout) as response:
        return json.load(response)


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n')


@dataclass
class RunningServices:
    control: str
    env: dict
    handles: dict

    def __iter__(self):
        # Existing provider-free callers can keep unpacking control and env.
        return iter((self.control,self.env))

    def stop(self,name):
        process=self.handles[name]
        if process.poll() is None:
            os.killpg(process.pid,signal.SIGTERM)
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGKILL);process.wait()


def child_environment():
    env = {key: value for key, value in os.environ.items()
           if key in {'PATH', 'HOME', 'TMPDIR', 'JAVA_HOME', 'DOCKER_HOST', 'DOCKER_CONTEXT'}}
    env.update(ANTHROPIC_API_KEY='', OPENAI_API_KEY='', WRANGLER_SEND_METRICS='false', WRANGLER_HIDE_BANNER='true')
    return env


@contextmanager
def services(out,application='coding'):
    out.mkdir(parents=True)
    control = secrets.token_hex(32)
    run_group = secrets.token_hex(16)
    processes, logs = [], []
    handles={}
    for base in [BACKEND, RUNTIME]:
        try:
            request(base + '/health', timeout=1)
        except Exception:
            continue
        raise RuntimeError('A test port is already occupied: ' + base)
    env = child_environment()
    env['FIELDRUNS_APPLICATION']=application
    env['FIELDRUNS_RUN_GROUP'] = run_group
    try:
        for name, command, base, extra in [
            ('backend', [str(ROOT / '.venv/bin/python'), 'server.py', '--out', str(out / 'backend')],
             BACKEND, {'FIELDRUNS_CONTROL_TOKEN': control}),
            ('runtime', [str(ROOT / '.venv/bin/python'), 'runtime_supervisor.py', '--out', str(out / 'runtime')], RUNTIME, {}),
        ]:
            handle = (out / (name + '.log')).open('w'); logs.append(handle)
            process = subprocess.Popen(command, cwd=ROOT, env={**env, **extra},
                                       stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
            handles[name]=process
            deadline = time.monotonic() + 60
            while True:
                if process.poll() is not None:
                    raise RuntimeError(name + ' failed; inspect the local service log')
                try:
                    request(base + '/health', timeout=1)
                    break
                except Exception:
                    if time.monotonic() > deadline:
                        raise RuntimeError(name + ' startup timed out')
                    time.sleep(.2)
        yield RunningServices(control,env,handles)
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL); process.wait()
        for handle in logs:
            handle.close()
        containers = subprocess.run(['docker','ps','-aq','--filter','label=fieldruns.run='+run_group],
                                    capture_output=True,text=True,timeout=10)
        identities = containers.stdout.split()
        if identities:
            subprocess.run(['docker','rm','-f',*identities],check=True,stdout=subprocess.DEVNULL,timeout=15)
