"""A process-level deadline around local workerd, separate from its JavaScript timer."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import hashlib
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent
WORKER = 'http://127.0.0.1:8895'
BACKEND = 'http://127.0.0.1:8892'


def exchange(url, body=None, headers=None, timeout=5):
    payload = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, payload, {'Content-Type': 'application/json', **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(1048577)
    if len(raw) > 1048576:
        raise ValueError('Execution output limit exceeded')
    return json.loads(raw)


class WorkerProcess:
    def __init__(self, folder):
        self.folder = folder; folder.mkdir(parents=True)
        self.token = secrets.token_hex(32)
        self.instance = uuid.uuid4().hex
        config = json.loads((ROOT / 'wrangler.jsonc').read_text())
        config['main'] = str(ROOT / 'worker.js')
        config['vars']['SUPERVISOR_TOKEN'] = self.token
        config['vars']['INSTANCE_ID'] = self.instance
        from app.applications import APPLICATIONS
        config['vars']['TOOL_NAMESPACE']=APPLICATIONS[os.environ.get('FIELDRUNS_APPLICATION','coding')]().namespace
        self.config = folder / 'worker-config.json'
        self.config.write_text(json.dumps(config))
        self.process = self.log = None

    def start(self):
        with socket.socket() as probe:
            probe.settimeout(.5)
            if probe.connect_ex(('127.0.0.1',8895)) == 0:
                raise RuntimeError('Execution worker port is occupied')
        self.log = (self.folder / 'worker.log').open('a')
        self.process = subprocess.Popen(['node', str(ROOT/'node_modules/wrangler/bin/wrangler.js'),
            'dev', '--local', '--config', str(self.config), '--ip', '127.0.0.1', '--port', '8895',
            '--inspector-port', '0'], cwd=ROOT, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 60
        while True:
            if self.process.poll() is not None:
                raise RuntimeError('Execution worker failed to start')
            try:
                if exchange(WORKER + '/health', timeout=1).get('instance') == self.instance:
                    return
            except Exception:
                if time.monotonic() > deadline:
                    self.stop(); raise RuntimeError('Worker startup deadline exceeded')
                time.sleep(.1)

    def stop(self):
        if self.process:
            try: os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError: pass
            try: self.process.wait(timeout=2)
            except subprocess.TimeoutExpired: pass
            try: os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            self.process.wait(timeout=5)
        if self.log: self.log.close()


class Supervisor(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, folder, timeout):
        self.worker = WorkerProcess(folder)
        self.deadline = timeout
        self.broken = False
        self.journal=folder/'execution-events.jsonl'
        self.execution_lock = threading.Lock()
        super().__init__(('127.0.0.1', 8893), Handler)
        try: self.worker.start()
        except Exception:
            self.server_close(); self.worker.stop(); raise

    def execute(self, body):
        if (set(body) != {'code','task_token'} or not isinstance(body['code'], str)
                or len(body['code']) > 64000 or not re.fullmatch('[a-f0-9]{48}', body['task_token'])):
            raise ValueError('Invalid execution input')
        with self.execution_lock:
            if self.broken:
                raise RuntimeError('Execution settlement requires operator reconciliation')
            identity = str(uuid.uuid4())
            headers = {'x-task-token': body['task_token']}
            lease = {'execution_id': identity, 'action': 'open'}
            exchange(BACKEND + '/_execution', lease, headers)
            receipt={'execution_id':identity,'task_fingerprint':hashlib.sha256(body['task_token'].encode()).hexdigest(),
                     'code_sha256':hashlib.sha256(body['code'].encode()).hexdigest()}
            restart = False
            try:
                self.record({'event':'opened',**receipt})
                result = exchange(WORKER + '/execute', {**body,'execution_id': identity},
                    {'x-supervisor-token': self.worker.token}, timeout=self.deadline)
            except Exception as error:
                self.worker.stop()
                restart = True
                result = {'error': 'Execution stopped by the process watchdog', 'watchdog_stopped': True,
                          'error_type': type(error).__name__, 'execution_id': identity}
            finally:
                try:
                    # Closing is marked independently before active work settles.
                    # A single running bounded verification may need both containers.
                    exchange(BACKEND + '/_execution', {**lease,'action':'close'}, headers, timeout=160)
                    self.record({'event':'closed',**receipt})
                except Exception:
                    self.broken = True
                    self.worker.stop()
                    restart = True
                    raise RuntimeError('Execution settlement uncertain; operator reconciliation required')
                finally:
                    if restart:
                        try: self.worker.start()
                        except Exception:
                            self.broken = True
                            raise
            response={**result,'execution_id': identity,'execution_closed': True}
            self.record({'event':'result',**receipt,'result':response})
            return response

    def record(self,event):
        with self.journal.open('a') as out:
            out.write(json.dumps({**event,'monotonic_ns':time.monotonic_ns()})+'\n');out.flush();os.fsync(out.fileno())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def send(self, status, value):
        raw = json.dumps(value).encode()
        self.send_response(status); self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_GET(self):
        ready = self.path == '/health' and not self.server.broken
        self.send((200 if ready else 503) if self.path == '/health' else 404, {'ready': ready})

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length',0))
            if self.path != '/execute' or not 0 < size <= 300000: raise ValueError('Invalid request')
            self.send(200,self.server.execute(json.loads(self.rfile.read(size))))
        except Exception as error:
            self.send(400,{'error': type(error).__name__})


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--timeout-seconds',type=float,default=180)
    args=parser.parse_args()
    if not 0 < args.timeout_seconds <= 180: raise SystemExit('Deadline must be within 180 seconds')
    server=Supervisor(args.out,args.timeout_seconds)
    def stop(*_): threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop)
    try: server.serve_forever()
    finally: server.server_close();server.worker.stop()
