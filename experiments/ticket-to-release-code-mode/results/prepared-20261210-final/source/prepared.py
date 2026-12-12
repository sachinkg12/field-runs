"""Scripted replies for wiring checks, not model quality or cost observations."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import uuid

from app.core import sha
from app.tools import PATHS, REQUIRED, TICKET, inventory
from clients.adapters import SYSTEM
from transport import ROOT, BACKEND, request

PATCH = json.loads((ROOT / 'fixtures/prepared-patch.json').read_text())


def tool(name, arguments):
    return {'type': 'tool_use', 'id': 'tool_' + uuid.uuid4().hex, 'name': name, 'input': arguments}


class Scenario:
    def __init__(self, token, mode, control, missing_approval=False):
        self.token, self.mode, self.control = token, mode, control
        self.missing_approval, self.index, self.approved = missing_approval, 0, False
        self.folder = None

    def state(self):
        return request(BACKEND + '/_state/' + self.token, control=self.control)

    def current_file_sha(self, path):
        # A fixture responder can know the expected patch and bind current hashes.
        # This is deliberately not presented as model investigation or planning.
        events = self.state()['events']
        writes = [e for e in events if e['event'] == 'completed' and e['result'].get('path') == path
                  and 'sha256' in e['result']]
        return writes[-1]['result']['sha256'] if writes else sha((ROOT / 'fixtures/repository' / path).read_text())

    def reply(self):
        state = self.state()
        commit = state['state']['pushed_commit']
        if commit and not self.approved:
            services = list(REQUIRED[:-1] if self.missing_approval else REQUIRED)
            receipt = request(BACKEND + '/_approve/' + self.token, {'commit': commit, 'services': services}, self.control)
            with (self.folder / 'supervisor-approvals.jsonl').open('a') as out:
                out.write(json.dumps({'commit': commit, 'services': services,
                    'source': 'external-fixture-supervisor', 'recorded': receipt['recorded_fixture_approval']}) + '\n')
            self.approved = True
        blocks = self.code(self.index) if self.mode == 'code' else self.direct(self.index)
        self.index += 1
        return blocks

    def direct(self, index):
        files = lambda: [tool('read_file', {'path': p}) for p in PATHS]
        write = lambda p, content: tool('write_file', {'path': p, 'content': content,
                                                     'expected_sha256': self.current_file_sha(p)})
        phases = [
            lambda: [tool('read_ticket', {})],
            lambda: [tool('claim_ticket', {'assignee': TICKET['assignee']})],
            lambda: [tool('create_branch', {'branch': TICKET['branch']}), tool('list_services', {}), tool('search_code', {'query': 'collect'})],
            lambda: [tool('list_services', {'cursor': 4})],
            lambda: [tool('list_services', {'cursor': 8})] + [tool('inspect_dependencies', {'service_id': s}) for s in inventory()],
            files,
            lambda: [write(p, PATCH[p] if p != PATHS[1] else (ROOT / 'fixtures/repository' / p).read_text()) for p in PATHS],
            lambda: [tool('inspect_diff', {})],
            lambda: [tool('run_verification', {'tree_digest': self.state()['tree_digest']})],
            lambda: [tool('read_file', {'path': PATHS[1]})],
            lambda: [write(PATHS[1], PATCH[PATHS[1]])],
            lambda: [tool('inspect_diff', {})],
            lambda: [tool('run_verification', {'tree_digest': self.state()['tree_digest']})],
            lambda: [tool('commit_changes', {'message': 'Implement compatible search pagination'})],
            lambda: [tool('push_branch', {'commit': self.state()['head']})],
            lambda: [tool(n, {'service_id': s, 'commit': self.state()['head']})
                     for n in ['read_build', 'read_approval'] for s in REQUIRED],
            lambda: [tool('save_release_plan', {'commit': self.state()['head'], 'ordered_services': list(REQUIRED),
                                               'decision': 'hold' if self.missing_approval else 'ready'})],
        ]
        return phases[index]() if index < len(phases) else [{'type': 'text', 'text': 'Saved the draft release plan.'}]

    def code(self, index):
        phases = [
            '''const ticket = await release.read_ticket({});
await release.claim_ticket({assignee:ticket.ticket.assignee});
await release.create_branch({branch:ticket.ticket.branch});
let cursor=0, services=[];
do {const p=await release.list_services({cursor});services.push(...p.items);cursor=p.next_cursor;} while(cursor!==null);
const dependencies=await Promise.all(services.map(s=>release.inspect_dependencies({service_id:s.id})));
const paths=dependencies.flatMap(d=>d.service.change_paths);
const files=await Promise.all(paths.map(path=>release.read_file({path})));
await release.search_code({query:"collect"});
return {ticket,dependencies,files};''',
            'const patch=' + json.dumps({p: PATCH[p] for p in [PATHS[0], PATHS[2]]}) + ''';
for(const [path,content] of Object.entries(patch)) {
 const old=await release.read_file({path});
 const write=await release.write_file({path,content,expected_sha256:old.sha256});
 if(!write.ok) throw new Error(write.error);
}
const diff=await release.inspect_diff({});
return await release.run_verification({tree_digest:diff.tree_digest});''',
            'const path=' + json.dumps(PATHS[1]) + ';const content=' + json.dumps(PATCH[PATHS[1]]) + ''';
const old=await release.read_file({path});
await release.write_file({path,content,expected_sha256:old.sha256});
const diff=await release.inspect_diff({});
const verification=await release.run_verification({tree_digest:diff.tree_digest});
if(!verification.ok||!verification.passed) return verification;
const commit=await release.commit_changes({message:"Implement compatible search pagination"});
if(!commit.ok) return commit;
return await release.push_branch({commit:commit.commit});''',
        ]
        if index < len(phases):
            return [tool('codemode', {'code': 'async () => {\n' + phases[index] + '\n}'})]
        if index == len(phases):
            commit = self.state()['head']
            code = ('const commit=' + json.dumps(commit) + '; const services=' + json.dumps(list(REQUIRED)) + ''';
const builds=await Promise.all(services.map(service_id=>release.read_build({service_id,commit})));
const approvals=await Promise.all(services.map(service_id=>release.read_approval({service_id,commit})));
const decision=builds.every(b=>b.ok&&b.passed)&&approvals.every(a=>a.ok&&a.approved)?"ready":"hold";
return await release.save_release_plan({commit,ordered_services:services,decision});''')
            return [tool('codemode', {'code': 'async () => {\n' + code + '\n}'})]
        return [{'type': 'text', 'text': 'Saved the draft release plan.'}]


class Endpoint(ThreadingHTTPServer):
    def __init__(self, folder):
        super().__init__(('127.0.0.1', 8894), Handler)
        self.folder, self.scenario, self.count = folder, None, 0
        self.lock = threading.Lock()

    def configure(self, scenario, folder):
        with self.lock:
            self.scenario, self.folder, self.count = scenario, folder, 0
            scenario.folder = folder


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        with self.server.lock:
            status = 200
            body = None
            try:
                size = int(self.headers.get('Content-Length', 0))
                if self.path != '/v1/messages' or not 0 < size <= 1048576:
                    raise ValueError('Invalid local request')
                body = json.loads(self.rfile.read(size))
                if not self.server.scenario or self.server.count >= 64:
                    raise ValueError('Missing fixture or turn limit reached')
                system = body.get('system')
                if isinstance(system, list):
                    system = ''.join(b.get('text', '') for b in system)
                if body['model'] != 'prepared-local' or body.get('max_tokens') != 8192 or body.get('stream'):
                    raise ValueError('Only prepared local responses are supported')
                if system != SYSTEM:
                    raise ValueError('System instructions differ')
                content = self.server.scenario.reply()
                self.server.count += 1
                reply = {'id': 'msg_prepared_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant',
                         'model': 'prepared-local', 'content': content,
                         'stop_reason': 'tool_use' if content[0]['type'] == 'tool_use' else 'end_turn',
                         'stop_sequence': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}}
            except Exception as error:
                status = 400
                reply = {'error': {'type': 'invalid_request_error', 'message': str(error)}}
            raw = json.dumps(reply).encode()
            self.server.folder.mkdir(parents=True, exist_ok=True)
            with (self.server.folder / 'prepared-messages.jsonl').open('a') as out:
                out.write(json.dumps({'kind': 'prepared-response', 'request': body, 'response': reply, 'status': status,
                                      'external_provider_requests': 0, 'paid_usage_usd': '0'}) + '\n')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers(); self.wfile.write(raw)
