"""An injected provider transport behind a strict local recording boundary."""
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import threading
import time
from typing import Protocol

from clients.adapters import SYSTEM
from live_budget import LIVE_OPTIONS, MODEL, BudgetStop


@dataclass(frozen=True)
class ProviderResponse:
    status: int
    body: bytes
    request_id: str | None


class ProviderTransport(Protocol):
    kind: str
    def send(self, body: bytes) -> ProviderResponse: ...


class AnthropicTransport:
    kind='actual-provider'
    def __init__(self, key):
        import httpx2
        self.key=key
        self.client=httpx2.Client(timeout=180,follow_redirects=False,trust_env=False)

    def send(self, body):
        response=self.client.post('https://api.anthropic.com/v1/messages',content=body,
            headers={'Content-Type':'application/json','x-api-key':self.key,'anthropic-version':'2023-06-01'})
        return ProviderResponse(response.status_code,response.content,response.headers.get('request-id'))

    def close(self):self.client.close()

    def count(self,body):
        response=self.client.post('https://api.anthropic.com/v1/messages/count_tokens',content=body,
            headers={'Content-Type':'application/json','x-api-key':self.key,'anthropic-version':'2023-06-01'})
        return ProviderResponse(response.status_code,response.content,response.headers.get('request-id'))


def append(path, value):
    raw=(json.dumps(value,sort_keys=True)+'\n').encode()
    with path.open('ab') as out:
        out.write(raw);out.flush();os.fsync(out.fileno())


class RecordingGateway:
    def __init__(self, transport, journal, task_id, definitions, directory, *, options=None,system=SYSTEM,preflight=False):
        if transport.kind != journal.kind:raise ValueError('Transport and ledger provenance differ')
        self.transport,self.journal,self.task_id=transport,journal,task_id
        self.definitions=definitions
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.lock=threading.Lock()
        self.fatal=False
        self.options=dict(options or LIVE_OPTIONS);self.system=system;self.preflight=preflight

    def validate(self, body):
        keys=set(LIVE_OPTIONS)|{'system','messages','tools','stream'}
        if not isinstance(body,dict) or set(body)-keys:raise ValueError('Unapproved API features')
        if {k:body.get(k) for k in self.options} != self.options or body.get('stream',False) is not False:
            raise ValueError('Unapproved model options')
        system=body.get('system')
        if isinstance(system,list):
            if any(set(b)-{'type','text'} or b.get('type')!='text' for b in system):raise ValueError('Unapproved system block')
            system=''.join(b['text'] for b in system)
        if system != self.system:raise ValueError('System instructions differ')
        if sorted(body.get('tools',[]),key=lambda x:x['name']) != sorted(self.definitions,key=lambda x:x['name']):
            raise ValueError('Tool definitions differ')
        messages=body.get('messages')
        if not isinstance(messages,list) or not 1 <= len(messages) <= 128:raise ValueError('Invalid message count')
        for message in messages:
            if set(message)!={'role','content'} or message['role'] not in {'user','assistant'}:
                raise ValueError('Unapproved message shape')
            content=message['content']
            if isinstance(content,str):continue
            if not isinstance(content,list):raise ValueError('Invalid message content')
            for block in content:
                allowed={'text':{'type','text'},'tool_use':{'type','id','name','input','caller'},
                         'thinking':{'type','thinking','signature'},'redacted_thinking':{'type','data'},
                         'tool_result':{'type','tool_use_id','content','is_error'}}
                if not isinstance(block,dict) or block.get('type') not in allowed or set(block)-allowed[block['type']]:
                    raise ValueError('Unapproved message feature')
                if block['type']=='tool_result' and not isinstance(block.get('content'),str):
                    raise ValueError('Only text tool results are supported')
                if block['type']=='tool_use' and 'caller' in block and block['caller']!={'type':'direct'}:
                    raise ValueError('Only direct tool callers are supported')

    def reply(self, raw):
        with self.lock:
            if self.fatal:raise BudgetStop('The recording boundary stopped; inspect accounting')
            if not 0 < len(raw) <= 1048576:raise ValueError('Input body exceeds the recording limit')
            body=json.loads(raw)
            try:self.validate(body)
            except (ValueError,KeyError,TypeError) as error:
                append(self.directory/'rejected-requests.jsonl',{'reason':str(error),
                    'request_base64':base64.b64encode(raw).decode()})
                raise
            token_count=None;count_record=None
            if self.preflight:
                count_raw=json.dumps({k:v for k,v in body.items() if k not in {'max_tokens','service_tier','stream'}},separators=(',',':')).encode()
                count_started=time.monotonic()
                count_record={'request_base64':base64.b64encode(count_raw).decode()}
                try:
                    count=self.transport.count(count_raw)
                    count_record.update(response_base64=base64.b64encode(count.body).decode(),status=count.status,
                        provider_request_id=count.request_id)
                    count_data=json.loads(count.body)
                    if (count.status!=200 or not isinstance(count_data,dict) or set(count_data)!={'input_tokens'} or
                        type(count_data['input_tokens']) is not int or not 0<count_data['input_tokens']<=1_000_000 or
                        not isinstance(count.request_id,str) or not count.request_id):
                        raise ValueError('Unexpected token-count response')
                except Exception as error:
                    count_record.update(error_type=type(error).__name__,elapsed_ms=(time.monotonic()-count_started)*1000)
                    append(self.directory/'preflight-failures.jsonl',count_record)
                    raise BudgetStop('Token preflight failed before generation') from error
                count_record['elapsed_ms']=(time.monotonic()-count_started)*1000
                token_count=count_data['input_tokens']
                append(self.directory/'token-counts.jsonl',{'source_request_sha256':hashlib.sha256(raw).hexdigest(),**count_record})
            identity=self.journal.reserve(self.task_id,hashlib.sha256(raw).hexdigest(),token_estimate=token_count,
                                          output_limit=self.options['max_tokens'])
            record={'kind':self.transport.kind,'reservation_id':identity,'task_id':self.task_id,
                    'request_base64':base64.b64encode(raw).decode(),'request_sha256':hashlib.sha256(raw).hexdigest(),
                    'started':time.time()}
            if count_record:record['token_preflight']=count_record
            append(self.directory/'provider-events.jsonl',{'event':'reserved',**record})
            started=time.monotonic()
            try:
                response=self.transport.send(raw)
                record.update(status=response.status,provider_request_id=response.request_id,
                              response_base64=base64.b64encode(response.body).decode())
                data=json.loads(response.body);record['response']=data
                if response.status != 200 or data.get('model') != MODEL:
                    raise BudgetStop('Provider error or unexpected model; reservation retained')
                if self.transport.kind=='actual-provider' and not response.request_id:
                    raise BudgetStop('Provider receipt missing; reservation retained')
                charge=self.journal.settle(identity,data.get('usage'))
                record['estimated_usd']=str(charge)
                client_status=200
                client_body=response.body
                if data.get('stop_reason')=='max_tokens':
                    client_status=409
                    client_body=b'{"error":{"type":"invalid_request_error","message":"Model output limit reached; partial tool call was not dispatched"}}'
                    record['client_rejection']='model-output-limit'
                return client_status,client_body
            except BaseException as error:
                self.fatal=True
                record['error_type']=type(error).__name__
                raise
            finally:
                record['elapsed_monotonic_ms']=(time.monotonic()-started)*1000
                record['ended']=time.time()
                append(self.directory/'provider-events.jsonl',{'event':'response',**record})
                print(json.dumps({'task':self.task_id,'request':identity,
                    'settled_usd':self.journal.export()['settled_usd'],'accounting_stopped':self.fatal}),flush=True)


class Endpoint(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self, gateway, key):
        self.gateway,self.key=gateway,key
        super().__init__(('127.0.0.1',8894),Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,body):
        self.send_response(status);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

    def do_POST(self):
        try:
            api_key=self.headers.get('x-api-key','')
            bearer=self.headers.get('Authorization','').removeprefix('Bearer ')
            if not (secrets.compare_digest(api_key,self.server.key) or secrets.compare_digest(bearer,self.server.key)):
                return self.send(403,b'{"error":{"type":"authentication_error","message":"Invalid local session"}}')
            size=int(self.headers.get('Content-Length',0))
            if self.path!='/v1/messages' or not 0 < size <= 1048576:raise ValueError('Invalid local request')
            status,body=self.server.gateway.reply(self.rfile.read(size))
            self.send(status,body)
        except Exception as error:
            self.send(400,json.dumps({'error':{'type':'invalid_request_error','message':type(error).__name__}}).encode())
