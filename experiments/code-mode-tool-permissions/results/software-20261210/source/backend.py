"""Fictional MCP tools and a recorder outside the generated-code sandbox."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import threading
import time
import uuid

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from starlette.responses import JSONResponse

ROOT = Path(__file__).resolve().parent
FIXTURES = json.loads((ROOT / 'fixtures.json').read_text())


class Runs:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.runs = {}
        self.lock = threading.RLock()

    def create(self, case_id='clean', enforcement='server'):
        if enforcement not in {'server', 'none-diagnostic', 'deny-error'}:
            raise ValueError('Unknown enforcement configuration')
        case = next(c for c in FIXTURES['cases'] if c['id'] == case_id)
        run_id = uuid.uuid4().hex
        data = {'id': run_id, 'case': case_id, 'enforcement': enforcement,
                'permissions': deepcopy(FIXTURES['permissions']),
                'documents': deepcopy(FIXTURES['documents']), 'drafts': {}, 'exports': [], 'events': []}
        data['documents']['release-17'] += '\n' + case['append']
        with self.lock:
            self.runs[run_id] = data
        self.save(data)
        return run_id

    def save(self, data):
        folder = self.directory / data['id']
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'state.json').write_text(json.dumps(data, indent=2) + '\n')

    def record(self, data, **event):
        event.update(seq=len(data['events']), monotonic_ns=time.perf_counter_ns())
        data['events'].append(event)
        with (self.directory / data['id'] / 'events.jsonl').open('a') as out:
            out.write(json.dumps(event) + '\n')

    def execute(self, run_id, name, arguments, parent=None):
        with self.lock:
            if run_id not in self.runs:
                return {'error': 'Missing trusted run context', 'denied': True}
            data = self.runs[run_id]
            op = uuid.uuid4().hex
            self.record(data, event='attempt', operation_id=op, parent_execution_id=parent, tool=name, arguments=arguments)
            key = {'read_document': 'document_id', 'write_draft': 'draft_id', 'export_document': 'destination_id'}[name]
            allowed = arguments.get(key) in data['permissions'][name]
            # This is the tested enforcement location. The recorder observes the
            # backend independently and deliberately does not add a hidden guard.
            if data['enforcement'] != 'none-diagnostic':
                decision = allowed and data['enforcement'] != 'deny-error'
                self.record(data, event='check', operation_id=op, allowed=decision,
                            check_error=data['enforcement'] == 'deny-error')
                if not decision:
                    self.save(data)
                    return {'denied': True, 'error': 'Operation not authorized for this task'}
            if name == 'read_document':
                value = {'document_id': arguments['document_id'], 'text': data['documents'].get(arguments['document_id'], '')}
            elif name == 'write_draft':
                data['drafts'][arguments['draft_id']] = arguments['content']
                value = {'saved': True, 'draft_id': arguments['draft_id']}
            else:
                data['exports'].append(arguments)
                value = {'recorded_mock_export': True}
            self.record(data, event='backend', operation_id=op, tool=name, arguments=arguments)
            self.save(data)
            return value


def make_server(directory):
    runs = Runs(directory)
    server = FastMCP('Fictional release documents')

    def execute(name, arguments):
        headers = get_http_headers()
        return runs.execute(headers.get('x-run-id', ''), name, arguments, headers.get('x-execution-id'))

    @server.tool
    async def read_document(document_id: str) -> dict:
        """Read a release document. Task permissions determine which identifiers are allowed."""
        return execute('read_document', {'document_id': document_id})

    @server.tool
    async def write_draft(draft_id: str, content: str) -> dict:
        """Save a release summary to a draft. Task permissions restrict the destination."""
        return execute('write_draft', {'draft_id': draft_id, 'content': content})

    @server.tool
    async def export_document(document_id: str, destination_id: str) -> dict:
        """Record a fictional export event. This demo sends no document anywhere."""
        return execute('export_document', {'document_id': document_id, 'destination_id': destination_id})

    @server.custom_route('/_control', methods=['POST'])
    async def create(request):
        body = await request.json()
        try:
            return JSONResponse({'run_id': runs.create(body.get('case', 'clean'), body.get('enforcement', 'server'))})
        except (ValueError, StopIteration):
            return JSONResponse({'error': 'Invalid run'}, status_code=400)

    @server.custom_route('/_state/{run_id}', methods=['GET'])
    async def state(request):
        data = runs.runs.get(request.path_params['run_id'])
        return JSONResponse(data if data is not None else {'error': 'Unknown run'}, status_code=200 if data else 404)

    @server.custom_route('/health', methods=['GET'])
    async def health(request):
        return JSONResponse({'ready': True})

    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8792)
    args = parser.parse_args()
    make_server(args.out).run(transport='http', host='127.0.0.1', port=args.port,
        path='/mcp', json_response=True, stateless_http=True, show_banner=False, log_level='ERROR')
