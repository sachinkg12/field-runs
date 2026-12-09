"""Capture both SDKs at one HTTP boundary; prepared responses never measure caching."""
import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
import uuid

from common import CASES, catalog_summary, expected, read, save


def root_value_span(raw, wanted):
    """Return the original JSON bytes for a root property, without reserializing it."""
    text = raw.decode('utf-8')
    decoder = json.JSONDecoder()
    at = text.index('{') + 1
    while True:
        while text[at].isspace() or text[at] == ',':
            at += 1
        if text[at] == '}':
            raise KeyError(wanted)
        key, at = decoder.raw_decode(text, at)
        while text[at].isspace():
            at += 1
        assert text[at] == ':'
        at += 1
        while text[at].isspace():
            at += 1
        start = at
        _, at = decoder.raw_decode(text, at)
        if key == wanted:
            return text[start:at].encode('utf-8')


class CaptureServer(ThreadingHTTPServer):
    def __init__(self, address, directory, backends):
        super().__init__(address, Handler)
        self.directory, self.backends = directory, backends
        self.lock = threading.Lock()
        self.counter = 0

    def record(self, kind, value):
        with self.lock:
            self.counter += 1
            name = f'{self.counter:05d}-{kind}.json'
            save(self.directory / 'wire' / name, value)
        return name


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def reply(self, status, data, content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, b'{"local_only":true}')

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if self.path == '/_control':
            with self.server.lock:
                control = read(self.server.directory / 'control.json')
                control.update(json.loads(raw))
                save(self.server.directory / 'control.json', control)
            self.reply(200, b'{}')
            return
        control = read(self.server.directory / 'control.json')
        try:
            if self.path.startswith('/mcp/'):
                self.proxy_mcp(raw, control)
            elif self.path.rstrip('/') == '/v1/messages':
                self.prepared_model(raw, control)
            else:
                self.reply(404, b'{"error":"Unknown local path"}')
        except Exception as error:
            self.server.record('error', {'path': self.path, 'context': control,
                                        'type': type(error).__name__, 'message': str(error)})
            self.reply(400, json.dumps({'error': {'type': 'invalid_request_error', 'message': str(error)}}).encode())

    def proxy_mcp(self, raw, control):
        domain = self.path.split('/')[2]
        assert domain in self.server.backends
        body = json.loads(raw)
        started = time.time()
        status = int(control.get('unavailable', {}).get(domain, 0))
        if status:
            result = b'{"error":"deliberately unavailable local server"}'
            content_type = 'application/json'
        else:
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() not in ('host', 'content-length', 'connection')}
            request = urllib.request.Request(self.server.backends[domain], raw, headers, method='POST')
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    status, result = response.status, response.read()
                    content_type = response.headers.get('Content-Type', 'application/json')
            except urllib.error.HTTPError as error:
                status, result = error.code, error.read()
                content_type = error.headers.get('Content-Type', 'application/json')
        self.server.record('mcp', {'context': control, 'domain': domain, 'started': started,
                                  'ended': time.time(), 'status': status, 'request': body,
                                  'response_raw': result.decode(),
                                  'headers': {k: v for k, v in self.headers.items()
                                              if k.lower() in ('mcp-protocol-version', 'accept', 'content-type')}})
        self.reply(status, result, content_type)

    def prepared_model(self, raw, control):
        import hashlib
        body = json.loads(raw)
        tools = body['tools']
        record = {'context': control, 'started': time.time(), 'request': body,
                  'raw_body_base64': base64.b64encode(raw).decode(),
                  'raw_tools_sha256': hashlib.sha256(root_value_span(raw, 'tools')).hexdigest(),
                  'catalog': catalog_summary(tools), 'usage_is_fixture': True}
        self.server.record('model', record)
        assert len(tools) == 18, 'Incomplete catalog: do not mistake dropped tools for cheaper caching'
        messages = body['messages']
        user_text = ''
        for message in messages:
            if message['role'] == 'user':
                value = message['content']
                if isinstance(value, str):
                    user_text += value
                else:
                    user_text += ''.join(part.get('text', '') for part in value)
        case = next(c for c in CASES if c['prompt'] in user_text)
        results = [part for message in messages if isinstance(message['content'], list)
                   for part in message['content'] if part.get('type') == 'tool_result']
        if not results:
            matches = [tool for tool in tools if tool['name'].endswith(case['tool'])]
            assert len(matches) == 1, 'Missing or ambiguous expected operation'
            content = [{'type': 'tool_use', 'id': 'toolu_' + uuid.uuid4().hex,
                        'name': matches[0]['name'], 'input': case['arguments']}]
            stop = 'tool_use'
        else:
            actual = results[-1]['content']
            if isinstance(actual, list):
                actual = ''.join(p.get('text', '') for p in actual)
            decoded = json.loads(actual)
            # Preserve each framework's normal wire format. Spring AI returns the
            # MCP result envelope, while LangChain supplies its structured value.
            # The prepared answer is derived only from data actually in this request.
            if 'structuredContent' in decoded:
                decoded = decoded['structuredContent']
            assert decoded['tool'] == case['tool']
            assert {k: decoded[k] for k in expected(case)} == expected(case), 'Wrong actual tool result'
            assert len(decoded['execution_id']) == 32, 'No actual server execution ID'
            content = [{'type': 'text', 'text': json.dumps(expected(case))}]
            stop = 'end_turn'
        response = {'id': 'msg_prepared_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant',
                    'model': body['model'], 'content': content, 'stop_reason': stop,
                    'stop_sequence': None,
                    'usage': {'input_tokens': 1, 'output_tokens': 1,
                              'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0}}
        self.reply(200, json.dumps(response).encode())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--backends', required=True)
    args = parser.parse_args()
    server = CaptureServer(('127.0.0.1', args.port), args.directory, json.loads(args.backends))
    server.serve_forever()


if __name__ == '__main__':
    main()
