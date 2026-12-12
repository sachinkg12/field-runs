"""MCP adapter and trusted local control plane; neither contains workflow dispatch cases."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import secrets
import threading

from fastmcp import FastMCP
from fastmcp.tools import Tool as McpTool, ToolResult
from fastmcp.server.dependencies import get_http_headers
from pydantic import PrivateAttr
from starlette.responses import JSONResponse

from app.core import (Context, Dispatcher, JsonRecorder, TaskRule, ReleasePolicy,
                      VerifiedCommit, ApprovalCheck, DependencyCheck, WindowCheck)
from app.repository import LocalGitRepository
from app.tools import TICKET, PATHS, REQUIRED, catalog, inventory
from app.verification import ContainerRunner, PythonVerifier, JavaVerifier
from app.applications import APPLICATIONS

ROOT = Path(__file__).resolve().parent


class Runs:
    def __init__(self, directory,application='coding'):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True)
        self.runs = {}
        self.receipts = {}
        self.lock = threading.RLock()
        self.application=APPLICATIONS[application]()
        self.tools=self.application.tools

    def create(self,require_execution=False):
        token = secrets.token_hex(24)
        folder = self.directory / token
        folder.mkdir()
        c=self.application.create(folder,require_execution)
        dispatcher = Dispatcher(c, self.tools, self.application.rules)
        with self.lock:
            self.runs[token] = dispatcher
            self.receipts[token] = []
        return token

    def call(self, token, name, arguments, parent):
        dispatcher = self.runs.get(token)
        if not dispatcher:
            return {'ok': False, 'denied': True, 'error': 'Missing trusted task context'}
        with dispatcher.context.lock:
            receipt = {'receipt': secrets.token_hex(16), 'tool': name, 'arguments': arguments, 'parent': parent}
            self.receipts[token].append(receipt)
            with (self.directory / token / 'mcp-calls.jsonl').open('a') as out:
                out.write(json.dumps(receipt, sort_keys=True) + '\n')
            return self.application.wire(dispatcher.call(name, arguments, parent, receipt['receipt']))

    def state(self, token):
        d = self.runs[token]
        with d.context.lock:
            state = {**d.context.state, 'executions': d.context.executions.snapshot()}
            return json.loads(json.dumps({'state': state, 'events': d.context.recorder.events,
                    'wire_calls': self.receipts[token], 'head': d.context.repository.head(),
                    'tree_digest': d.context.repository.digest()}))

    def execution(self, token, identity, action):
        d = self.runs[token]
        if action == 'open': d.context.executions.open(identity)
        elif action == 'close':
            if not d.context.executions.close(identity):return
        else: raise ValueError('Invalid execution transition')
        with d.context.lock:
            d.context.recorder.append({'event': 'execution-' + action, 'execution_id': identity})

    def approve(self, token, commit, services):
        d = self.runs[token]
        with d.context.lock:
            if commit != d.context.state['pushed_commit'] or any(s not in REQUIRED for s in services):
                raise ValueError('Approval must name a pushed commit and affected services')
            for service in services:
                d.context.state['approvals'][service] = commit
            d.context.recorder.append({'event': 'fixture-approval', 'commit': commit, 'services': services,
                                       'source': 'external-fixture-supervisor'})


class BoundTool(McpTool):
    _runs: object = PrivateAttr()

    async def run(self, arguments):
        headers = get_http_headers()
        result = await asyncio.to_thread(self._runs.call, headers.get('x-task-token', ''),
                                        self.name, arguments, headers.get('x-execution-id'))
        return ToolResult(content=result, structured_content=result)


def make_server(directory, control):
    runs = Runs(directory,os.environ.get('FIELDRUNS_APPLICATION','coding'))
    server = FastMCP('Local ticket and release application')
    for tool in runs.tools:
        bound = BoundTool(name=tool.name, description=tool.description, parameters=tool.schema)
        bound._runs = runs
        server.add_tool(bound)

    def authorized(request):
        return secrets.compare_digest(request.headers.get('x-control-token', ''), control)

    @server.custom_route('/health', methods=['GET'])
    async def health(request):
        return JSONResponse({'ready': True, 'model_access': 'disabled'})

    @server.custom_route('/_runs', methods=['POST'])
    async def create(request):
        if not authorized(request):
            return JSONResponse({'error': 'Not authorized'}, status_code=403)
        body=await request.json()
        if set(body)-{'require_execution'} or type(body.get('require_execution',False)) is not bool:
            return JSONResponse({'error':'Invalid task configuration'},status_code=400)
        return JSONResponse({'task_token': await asyncio.to_thread(runs.create,body.get('require_execution',False))})

    @server.custom_route('/_state/{token}', methods=['GET'])
    async def state(request):
        if not authorized(request):
            return JSONResponse({'error': 'Not authorized'}, status_code=403)
        try:
            return JSONResponse(await asyncio.to_thread(runs.state, request.path_params['token']))
        except KeyError:
            return JSONResponse({'error': 'Unknown task'}, status_code=404)

    @server.custom_route('/_approve/{token}', methods=['POST'])
    async def approve(request):
        if not authorized(request):
            return JSONResponse({'error': 'Not authorized'}, status_code=403)
        body = await request.json()
        try:
            await asyncio.to_thread(runs.approve, request.path_params['token'], body['commit'], body['services'])
            return JSONResponse({'recorded_fixture_approval': True})
        except (KeyError, ValueError):
            return JSONResponse({'error': 'Invalid fixture approval'}, status_code=400)

    @server.custom_route('/_execution', methods=['POST'])
    async def execution(request):
        body = await request.json()
        try:
            import uuid
            identity = str(uuid.UUID(body['execution_id']))
            await asyncio.to_thread(runs.execution, request.headers.get('x-task-token', ''), identity, body['action'])
            return JSONResponse({'settled': True})
        except (KeyError, ValueError, TypeError):
            return JSONResponse({'error': 'Invalid execution context'}, status_code=403)
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8892)
    args = parser.parse_args()
    control = os.environ.get('FIELDRUNS_CONTROL_TOKEN')
    if not control:
        raise SystemExit('A separate local control token is required')
    make_server(args.out, control).run(transport='http', host='127.0.0.1', port=args.port,
        path='/mcp', json_response=True, stateless_http=True, show_banner=False, log_level='ERROR')
