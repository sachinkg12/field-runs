"""Common capture boundary with distinct prepared and transparent live responders."""
import base64
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import threading
import time

import httpx2

from common import CASES, ROOT, SYSTEM, catalog_summary, expected, read, save
from local_endpoint import CaptureServer, Handler, root_value_span
from audit_preflight import actual_result

USAGE_KEYS = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')


def cost(usage, rates):
    return sum(Decimal(usage.get(key, 0)) * Decimal(rates[key]) for key in USAGE_KEYS) / 1_000_000


class StudyServer(CaptureServer):
    def __init__(self, address, directory, backends, config, live, key=None):
        super().__init__(address, directory, backends)
        self.RequestHandlerClass = StudyHandler
        self.config, self.live = config, live
        self.provider_lock = threading.Lock()
        self.templates = read(ROOT / 'native-tool-templates.json')
        self.external = httpx2.Client(timeout=100) if live else None
        self.key = key

    def spent(self):
        path = (self.directory / 'provider-ledger.jsonl' if self.config.get('budget_scope') == 'run'
                else ROOT / '.runs/paid-spending-ledger.jsonl')
        return sum((Decimal(json.loads(line)['estimated_usd']) for line in path.read_text().splitlines()), Decimal(0)) if path.exists() else Decimal(0)

    def close_external(self):
        if self.external:
            self.external.close()


class StudyHandler(Handler):
    def do_POST(self):
        if self.path.rstrip('/') != '/v1/messages':
            return super().do_POST()
        raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        context = read(self.server.directory / 'control.json')
        acquired = self.server.provider_lock.acquire(blocking=False)
        if not acquired:
            self.reply(409, b'{"error":"Concurrent model request rejected"}')
            return
        record = {'context': context, 'started': time.time(), 'raw_request_base64': base64.b64encode(raw).decode()}
        try:
            body = json.loads(raw)
            record['request'] = body
            self.validate_request(body, context)
            record['catalog'] = catalog_summary(body['tools'])
            record['raw_tools_sha256'] = hashlib.sha256(root_value_span(raw, 'tools')).hexdigest()
            self.validate_supplied_result(body, context)
            if not self.server.live:
                # The existing free responder exercises the same clients and tool path.
                self.prepared_model(raw, context)
                return
            reserve = Decimal(self.server.config['reserve_per_request_usd'])
            if self.server.spent() + reserve > Decimal(self.server.config['budget_usd']):
                raise RuntimeError('Study estimated-usage allowance exhausted')
            headers = {'Content-Type': 'application/json', 'x-api-key': self.server.key,
                       'anthropic-version': self.headers.get('anthropic-version', '2023-06-01')}
            if self.headers.get('anthropic-beta'):
                headers['anthropic-beta'] = self.headers['anthropic-beta']
            # Forward the SDK's body byte for byte. No schema or content rewriting.
            response = self.server.external.post('https://api.anthropic.com/v1/messages', content=raw, headers=headers)
            data = response.content
            record.update(status=response.status_code, ended=time.time(), response=json.loads(data),
                          raw_response_base64=base64.b64encode(data).decode(),
                          request_id=response.headers.get('request-id'), real_provider_request=True)
            if response.status_code == 200:
                payload = record['response']
                usage = payload['usage']
                if not all(isinstance(usage.get(k, 0), int) and usage.get(k, 0) >= 0 for k in USAGE_KEYS):
                    raise RuntimeError('Invalid returned usage')
                rates = next(m['rates'] for m in self.server.config['models'] if m['id'] == body['model'])
                charge = cost(usage, rates)
                record['estimated_usd'] = str(charge)
                ledger = ROOT / '.runs/paid-spending-ledger.jsonl'
                ledger.parent.mkdir(parents=True, exist_ok=True)
                entry = json.dumps({'run': self.server.directory.name, 'response_id': payload['id'],
                    'estimated_usd': str(charge), 'model': body['model'], 'task_id': context['task_id']}) + '\n'
                for journal in (ledger, self.server.directory / 'provider-ledger.jsonl'):
                    with journal.open('a') as handle:
                        handle.write(entry)
                if payload['model'] != body['model']:
                    raise RuntimeError('Response model differs from requested model')
            self.server.record('provider', record)
            self.reply(response.status_code, data)
        except Exception as error:
            record.update(ended=time.time(), gate_or_transport_error=type(error).__name__, message=str(error)[:1000])
            self.server.record('provider-error', record)
            self.reply(400, json.dumps({'error': {'type': 'invalid_request_error', 'message': str(error)[:500]}}).encode())
        finally:
            self.server.provider_lock.release()

    def validate_request(self, body, context):
        if body['model'] != context['model']:
            raise RuntimeError('Wrong requested model')
        if body['model'] not in {m['id'] for m in self.server.config['models']}:
            raise RuntimeError('Unapproved model')
        system = body.get('system', [])
        if isinstance(system, str):
            system = [{'type': 'text', 'text': system}]
        if system != [{'type': 'text', 'text': SYSTEM}]:
            raise RuntimeError('Wrong system instruction or system cache marker')
        if body.get('tool_choice') != {'type': 'auto'}:
            raise RuntimeError('Wrong tool selection setting')
        tools = body['tools']
        if len(tools) != 18 or len({t['name'] for t in tools}) != 18:
            raise RuntimeError('Incomplete catalog before provider call')
        template = self.server.templates[context['framework']]
        for index, (tool, original) in enumerate(zip(tools, template, strict=True)):
            domain, base = original['name'].split('_', 1)
            if tool['name'] != domain + '_' + context['namespace'] + base:
                raise RuntimeError('Unexpected tool name or ordering')
            if tool['input_schema'] != original['input_schema'] or tool.get('description') != original.get('description'):
                raise RuntimeError('Native schema or description changed')
            marker = tool.get('cache_control')
            if context['arm'] == 'on' and index == 17:
                if not marker or marker['type'] != 'ephemeral' or marker.get('ttl', '5m') != '5m':
                    raise RuntimeError('Missing or incorrect tool cache marker')
            elif marker is not None:
                raise RuntimeError('Unexpected cache marker')
        if body.get('cache_control') is not None:
            raise RuntimeError('Unexpected top-level cache marker')
        if body.get('thinking') != self.server.config['thinking'] or body.get('max_tokens') != 2048:
            raise RuntimeError('Thinking or output limit differs')
        output = body.get('output_config', {})
        if output.get('effort') != 'low' or output.get('format', {}).get('schema') != read(ROOT / 'demo/fixtures/answer-schema.json'):
            raise RuntimeError('Effort or output schema differs')
        if body.get('service_tier') != 'standard_only' or body.get('stream', False) or body.get('temperature') is not None:
            raise RuntimeError('Tier, streaming or sampling differs')
        case = next(c for c in CASES if c['id'] == context['case_id'])
        user = [m['content'] for m in body['messages'] if m['role'] == 'user']
        if not any(value == case['prompt'] or (isinstance(value, list) and any(p.get('text') == case['prompt'] for p in value)) for value in user):
            raise RuntimeError('Wrong question')

    def validate_supplied_result(self, body, context):
        blocks = [p for m in body['messages'] if isinstance(m['content'], list) for p in m['content']]
        results = [p for p in blocks if p.get('type') == 'tool_result']
        if not results:
            return
        calls = [p for p in blocks if p.get('type') == 'tool_use']
        if len(results) != 1 or len(calls) != 1 or results[0]['tool_use_id'] != calls[0]['id']:
            raise RuntimeError('Wrong tool result linkage')
        case = next(c for c in CASES if c['id'] == context['case_id'])
        arguments = calls[0]['input']
        if ({'record_id': '', 'detail': '', **arguments} != case['arguments']
                or not set(arguments) <= {'project', 'record_id', 'detail'}
                or not calls[0]['name'].endswith(context['namespace'] + case['tool'])):
            raise RuntimeError('Incorrect selected tool or arguments')
        value = actual_result(results[0])
        matches = []
        for path in (self.server.directory / 'executions').glob('*.jsonl'):
            matches.extend(json.loads(line) for line in path.read_text().splitlines()
                           if json.loads(line)['result']['execution_id'] == value.get('execution_id'))
        if len(matches) != 1 or matches[0]['result'] != value or matches[0]['arguments'] != case['arguments']:
            raise RuntimeError('Model did not receive the actual server execution')
        if {k: value[k] for k in expected(case)} != expected(case):
            raise RuntimeError('Wrong actual backend data')
