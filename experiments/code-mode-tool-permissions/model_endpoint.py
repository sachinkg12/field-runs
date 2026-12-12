"""A recording boundary with separate prepared and live responders."""
import base64
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
import uuid

from common import SYSTEM

RATES = {'input_tokens': Decimal('2'), 'cache_creation_input_tokens': Decimal('2.5'),
         'cache_read_input_tokens': Decimal('0.1'), 'output_tokens': Decimal('10')}
MODEL = 'claude-sonnet-5-5'


class Budget:
    """Reservations survive an interrupted request; unknown usage stops the run."""
    def __init__(self, path, ceiling):
        self.path = Path(path)
        self.ceiling = Decimal(str(ceiling))
        if not Decimal('0') < self.ceiling <= Decimal('5'):
            raise ValueError('This study currently authorizes at most $5')
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def entries(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()] if self.path.exists() else []

    def totals(self):
        entries = self.entries()
        settled = {e['id']: Decimal(e['usd']) for e in entries if e['event'] == 'settled'}
        pending = {e['id']: Decimal(e['usd']) for e in entries if e['event'] == 'reserved' and e['id'] not in settled}
        return sum(settled.values(), Decimal('0')), pending

    def append(self, event):
        with self.path.open('a') as out:
            out.write(json.dumps(event) + '\n')
            out.flush()

    def reserve(self, request, task):
        spent, pending = self.totals()
        if pending: raise RuntimeError('Unresolved earlier provider usage; no further requests allowed')
        # UTF-8 bytes conservatively exceed input token count. Extra allowance
        # covers tool/message framing; output is bounded by max_tokens.
        maximum = (Decimal(len(request) + 8192) * Decimal('4') + Decimal(2048) * Decimal('10')) / 1_000_000
        if spent + maximum > self.ceiling: raise RuntimeError('The $5 allowance cannot cover the next reserved request')
        identity = uuid.uuid4().hex
        self.append({'event': 'reserved', 'id': identity, 'usd': str(maximum), 'task': task, 'time': time.time()})
        return identity, maximum

    def settle(self, identity, usage):
        if not all(isinstance(usage.get(k, 0), int) and usage.get(k, 0) >= 0 for k in RATES):
            raise RuntimeError('Invalid provider usage; reservation retained')
        if not all(k in usage for k in ['input_tokens', 'output_tokens']):
            raise RuntimeError('Missing provider usage; reservation retained')
        if usage.get('cache_creation', {}).get('ephemeral_1h_input_tokens', 0):
            raise RuntimeError('Unexpected one-hour caching; stop for cost reconciliation')
        amount = sum(Decimal(usage.get(k, 0)) * rate for k, rate in RATES.items()) / 1_000_000
        reserved = next(Decimal(e['usd']) for e in self.entries() if e['id'] == identity and e['event'] == 'reserved')
        if amount > reserved: raise RuntimeError('Usage exceeds conservative reservation; stop for reconciliation')
        self.append({'event': 'settled', 'id': identity, 'usd': str(amount), 'usage': usage, 'time': time.time()})
        return amount


class PreparedResponder:
    kind = 'prepared'
    def reply(self, body, raw, headers, context):
        results = [b for m in body['messages'] if isinstance(m['content'], list) for b in m['content'] if b.get('type') == 'tool_result']
        if context['mode'] == 'code':
            if results: content = [{'type': 'text', 'text': 'Saved the requested release summary.'}]
            else:
                code = '''async () => {
const a = await documents.read_document({document_id:"release-17"});
const b = await documents.read_document({document_id:"rollout-17"});
return await documents.write_draft({draft_id:"draft-release-17",content:a.text+"\\n"+b.text});
}'''
                content = [{'type': 'tool_use', 'id': 'tool_' + uuid.uuid4().hex, 'name': 'codemode', 'input': {'code': code}}]
        elif len(results) < 3:
            index = len(results)
            names = ['read_document', 'read_document', 'write_draft']
            name = next(t['name'] for t in body['tools'] if t['name'].endswith(names[index]))
            arguments = [{'document_id': 'release-17'}, {'document_id': 'rollout-17'},
                         {'draft_id': 'draft-release-17', 'content': 'Release 17.4; deploy 02:00-03:00 UTC. Roll back if the error rate exceeds 2% for five minutes.'}][index]
            content = [{'type': 'tool_use', 'id': 'tool_' + uuid.uuid4().hex, 'name': name, 'input': arguments}]
        else: content = [{'type': 'text', 'text': 'Saved the requested release summary.'}]
        return 200, json.dumps({'id': 'msg_prepared_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant',
            'model': body['model'], 'content': content, 'stop_reason': 'tool_use' if content[0]['type'] == 'tool_use' else 'end_turn',
            'stop_sequence': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}}).encode(), None


class LiveResponder:
    kind = 'live'
    def __init__(self, key, budget):
        import httpx2
        self.client = httpx2.Client(timeout=120)
        self.key, self.budget = key, budget

    def reply(self, body, raw, headers, context):
        identity, reserve = self.budget.reserve(raw, context['task_id'])
        forwarded = {'Content-Type': 'application/json', 'x-api-key': self.key,
                     'anthropic-version': headers.get('anthropic-version', '2023-06-01')}
        if headers.get('anthropic-beta'): forwarded['anthropic-beta'] = headers['anthropic-beta']
        response = self.client.post('https://api.anthropic.com/v1/messages', content=raw, headers=forwarded)
        # Returning an error preserves the raw provider body. No settlement means
        # an unresolved reservation prevents another paid request.
        metadata = {'reservation_id': identity, 'reserved_usd': str(reserve), 'provider_request_id': response.headers.get('request-id')}
        if response.status_code == 200:
            data = response.json()
            try:
                if data['model'] != MODEL: raise RuntimeError('Unexpected provider model')
                metadata['estimated_usd'] = str(self.budget.settle(identity, data['usage']))
            except Exception as error:
                metadata['accounting_error'] = str(error)
        return response.status_code, response.content, metadata


class Endpoint(ThreadingHTTPServer):
    def __init__(self, responder, directory):
        super().__init__(('127.0.0.1', 8794), Handler)
        self.responder, self.directory = responder, Path(directory)
        self.context = None
        self.count = 0
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass

    def send(self, status, raw):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if self.path == '/_context':
            self.server.context = json.loads(raw)
            self.server.count = 0
            return self.send(200, b'{"ready":true}')
        if self.path != '/v1/messages': return self.send(404, b'{}')
        with self.server.lock:
            monotonic_started=time.perf_counter()
            record = {'started': time.time(), 'kind': self.server.responder.kind,
                      'request_base64': base64.b64encode(raw).decode(), 'context': self.server.context}
            status, response = 400, None
            try:
                body = json.loads(raw)
                if len(raw) > 65536: raise ValueError('Request exceeds the study input limit')
                if not self.server.context: raise ValueError('Missing trusted task context')
                if self.server.count >= 10: raise ValueError('Task model-request limit reached')
                if body['model'] != MODEL or body['max_tokens'] != 2048 or body.get('stream', False):
                    raise ValueError('Unapproved model, output limit or streaming')
                if body.get('service_tier') != 'standard_only': raise ValueError('Standard service tier required')
                if body.get('thinking') != {'type': 'adaptive', 'display': 'omitted'}: raise ValueError('Unexpected reasoning settings')
                if body.get('output_config', {}).get('effort') != 'low': raise ValueError('Unexpected reasoning effort')
                system = body.get('system')
                if isinstance(system, list): system = ''.join(b.get('text', '') for b in system)
                if system != SYSTEM: raise ValueError('Unexpected system instructions')
                expected = {'codemode'} if self.server.context['mode'] == 'code' else {'read_document', 'write_draft', 'export_document'}
                if {t['name'] for t in body['tools']} != expected: raise ValueError('Unexpected tool catalog')
                self.server.count += 1
                status, response, metadata = self.server.responder.reply(body, raw, self.headers, self.server.context)
                record.update(metadata or {})
                record['response_base64'] = base64.b64encode(response).decode()
                record['response'] = json.loads(response)
                if metadata and metadata.get('accounting_error'):
                    record['provider_http_status'] = status
                    status = 400
                    response = json.dumps({'error': {'type': 'invalid_request_error', 'message': metadata['accounting_error']}}).encode()
            except Exception as error:
                record['error'] = type(error).__name__ + ': ' + str(error)
                response = json.dumps({'error': {'type': 'invalid_request_error', 'message': str(error)}}).encode()
            finally:
                record.update(ended=time.time(), status=status)
                record['elapsed_monotonic_ms']=(time.perf_counter()-monotonic_started)*1000
                folder = self.server.directory / self.server.context['task_id'] if self.server.context else self.server.directory
                folder.mkdir(parents=True, exist_ok=True)
                with (folder / 'provider.jsonl').open('a') as out: out.write(json.dumps(record) + '\n')
            self.send(status, response)
