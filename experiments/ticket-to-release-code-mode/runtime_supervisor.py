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

    def start(self, cancel=None):
        if cancel is not None and cancel.is_set():
            raise RuntimeError('Worker startup cancelled')
        with socket.socket() as probe:
            probe.settimeout(.5)
            if probe.connect_ex(('127.0.0.1',8895)) == 0:
                raise RuntimeError('Execution worker port is occupied')
        # A restarted worker must prove its own readiness, not an older instance's.
        config = json.loads(self.config.read_text())
        self.instance = uuid.uuid4().hex
        config['vars']['INSTANCE_ID'] = self.instance
        self.config.write_text(json.dumps(config))
        self.log = (self.folder / 'worker.log').open('a')
        self.process = subprocess.Popen(['node', str(ROOT/'node_modules/wrangler/bin/wrangler.js'),
            'dev', '--local', '--config', str(self.config), '--ip', '127.0.0.1', '--port', '8895',
            '--inspector-port', '0'], cwd=ROOT, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 60
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise RuntimeError('Worker startup cancelled')
                if self.process.poll() is not None:
                    raise RuntimeError('Execution worker failed to start')
                if time.monotonic() > deadline:
                    raise RuntimeError('Worker startup deadline exceeded')
                try:
                    ready = exchange(WORKER + '/health', timeout=1).get('instance') == self.instance
                    if ready and not (cancel is not None and cancel.is_set()):
                        return
                except (OSError, ValueError):
                    pass
                if cancel is None:
                    time.sleep(.1)
                else:
                    cancel.wait(.1)
        except Exception:
            self.stop()
            raise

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
        self.process = self.log = None


class WorkerUnavailable(RuntimeError):
    """No execution may be admitted until a worker is ready and settlement is known."""
    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class Supervisor(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, folder, timeout):
        self.worker = WorkerProcess(folder)
        self.deadline = timeout
        self.broken = False
        self.recovering = False
        self.stopping = threading.Event()
        self.recovery_thread = None
        self.journal=folder/'execution-events.jsonl'
        self.journal_lock = threading.Lock()
        self.execution_lock = threading.Lock()
        super().__init__(('127.0.0.1', 8893), Handler)
        try: self.worker.start()
        except Exception:
            self.server_close(); self.worker.stop(); raise

    @property
    def ready(self):
        return not (self.broken or self.recovering or self.stopping.is_set())

    def server_close(self):
        self.stopping.set()
        # Startup polls this cancellation event; never leave a recovery child behind.
        # An in-flight execution can publish its recovery thread during settlement.
        # Capture it after that execution releases the lock, then join outside it.
        with self.execution_lock:
            recovery = self.recovery_thread
        if recovery is not None:
            recovery.join()
        with self.execution_lock:
            self.worker.stop()
        super().server_close()

    def recover(self, receipt):
        try:
            self.record({'event':'worker-recovery-started', **receipt})
            self.worker.start(cancel=self.stopping)
            self.record({'event':'worker-ready', **receipt, 'worker_instance':self.worker.instance})
        except Exception as error:
            with self.execution_lock:
                self.broken = True
            self.record({'event':'worker-recovery-failed', **receipt, 'error_type':type(error).__name__})
        finally:
            with self.execution_lock:
                self.recovering = False

    def execute(self, body):
        if (set(body) != {'code','task_token'} or not isinstance(body['code'], str)
                or len(body['code']) > 64000 or not re.fullmatch('[a-f0-9]{48}', body['task_token'])):
            raise ValueError('Invalid execution input')
        with self.execution_lock:
            if self.stopping.is_set():
                raise WorkerUnavailable('Execution supervisor is stopping')
            if self.broken:
                raise WorkerUnavailable('Execution requires operator reconciliation')
            if self.recovering:
                raise WorkerUnavailable('Execution worker is recovering', retryable=True)
            identity = str(uuid.uuid4())
            headers = {'x-task-token': body['task_token']}
            lease = {'execution_id': identity, 'action': 'open'}
            exchange(BACKEND + '/_execution', lease, headers)
            receipt={'execution_id':identity,'task_fingerprint':hashlib.sha256(body['task_token'].encode()).hexdigest(),
                     'code_sha256':hashlib.sha256(body['code'].encode()).hexdigest()}
            restart = False
            timing = {}
            dispatched = time.monotonic_ns()
            try:
                self.record({'event':'opened',**receipt})
                dispatched = time.monotonic_ns()
                result = exchange(WORKER + '/execute', {**body,'execution_id': identity},
                    {'x-supervisor-token': self.worker.token}, timeout=self.deadline)
            except Exception as error:
                self.recovering = True
                stop_requested = time.monotonic_ns()
                try:
                    self.worker.stop()
                except Exception:
                    self.broken = True
                    self.recovering = False
                    raise RuntimeError('Worker termination uncertain; operator reconciliation required')
                stopped = time.monotonic_ns()
                timing = {'dispatch_to_stop_ms': (stopped-dispatched)/1000000,
                          'termination_ms': (stopped-stop_requested)/1000000}
                # Terminate first. Durable logging must not postpone the kill.
                self.record({'event':'worker-stop-requested', **receipt, 'monotonic_ns':stop_requested})
                self.record({'event':'worker-stopped', **receipt, 'monotonic_ns':stopped})
                restart = True
                result = {'error': 'Execution stopped by the process watchdog', 'watchdog_stopped': True,
                          'error_type': type(error).__name__, 'execution_id': identity}
            finally:
                try:
                    # Closing is marked independently before active work settles.
                    # A single running bounded verification may need both containers.
                    settling = time.monotonic_ns()
                    exchange(BACKEND + '/_execution', {**lease,'action':'close'}, headers, timeout=160)
                    timing['settlement_ms'] = (time.monotonic_ns()-settling)/1000000
                    self.record({'event':'closed',**receipt})
                except Exception:
                    self.broken = True
                    self.recovering = False
                    self.worker.stop()
                    raise RuntimeError('Execution settlement uncertain; operator reconciliation required')
            response={**result,'execution_id': identity,'execution_closed': True,
                      'worker_recovering': restart, 'timing_ms': timing}
            self.record({'event':'result',**receipt,'result':response})
            if restart:
                # Settlement is already confirmed. Cold startup must not extend the
                # watchdog response; readiness and admission stay closed meanwhile.
                self.recovery_thread = threading.Thread(target=self.recover, args=(receipt,),
                    name='execution-worker-recovery', daemon=True)
                try:
                    self.recovery_thread.start()
                except Exception:
                    self.recovery_thread = None
                    self.broken = True
                    self.recovering = False
                    raise
            return response

    def record(self,event):
        with self.journal_lock, self.journal.open('a') as out:
            out.write(json.dumps({'monotonic_ns':time.monotonic_ns(),**event})+'\n');out.flush();os.fsync(out.fileno())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def send(self, status, value):
        raw = json.dumps(value).encode()
        self.send_response(status); self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_GET(self):
        ready = self.path == '/health' and self.server.ready
        self.send((200 if ready else 503) if self.path == '/health' else 404,
                  {'ready': ready, 'recovering': self.server.recovering})

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length',0))
            if self.path != '/execute' or not 0 < size <= 300000: raise ValueError('Invalid request')
            self.send(200,self.server.execute(json.loads(self.rfile.read(size))))
        except WorkerUnavailable as error:
            self.send(503,{'error': str(error), 'retryable': error.retryable})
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
