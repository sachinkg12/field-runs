"""Three tiny credential checks. Defaults to no network; never prints keys/headers.

Charges belong to the approved USD 5 pilot, not a fresh allowance per invocation.
This does not implement or validate the cross-provider tool-calling experiment.
"""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import time
import urllib.error
import urllib.request
import uuid
from zoneinfo import ZoneInfo
import certifi

ROOT=Path(__file__).resolve().parent
PRIVATE=ROOT.parents[1]/'.private/ticket-to-release-code-mode'
KEY_FILE=ROOT.parents[1]/'.private/code-mode-tool-permissions/.env'
JOURNAL=PRIVATE/'multi-provider-pilot-5.json'
PROMPT='Reply with exactly OK.'
PILOT_CAP=Decimal('5')
SMOKE_CAP=Decimal('0.10')
RESERVATION=Decimal('0.03')
AUTHORIZATION={'id':'multi-provider-python-pilot-20261210','ceiling_usd':'5',
    'scope':'Python pilot: Sonnet 5.5, GPT-6.2 Sol, Gemini 4 Hydrogen; both workloads/modes; paid smoke and failures included',
    'instruction':'yes i approve $5 pilot cap; approved, keys added, go ahead. Plan a simple run to see if keys are working',
    'old_balance_added':False}


def now():return datetime.now(ZoneInfo('America/Los_Angeles')).isoformat()
def clone(x):return json.loads(json.dumps(x))
def number(x):
    if type(x) is not int or x<0:raise ValueError('Missing or invalid token accounting')
    return x


@dataclass(frozen=True)
class Provider:
    name:str
    model:str
    key_name:str
    endpoint:str
    input_rate:Decimal
    output_rate:Decimal
    cached_rate:Decimal
    payload:object
    output:object
    usage:object
    headers:object


def anthropic_usage(r):
    u=r['usage']
    if any(u.get(k,0)!=0 for k in ('cache_creation_input_tokens','cache_read_input_tokens')):
        raise ValueError('Unexpected cache usage in tiny Claude check')
    if any(v for v in (u.get('server_tool_use') or {}).values()):raise ValueError('Unexpected hosted tools')
    if any(v for v in (u.get('cache_creation') or {}).values()):raise ValueError('Unexpected cache writes')
    for key,value in [('service_tier','standard'),('inference_geo','global'),('speed','standard')]:
        if u.get(key,value)!=value:raise ValueError('Unexpected price modifier')
    return {'input':number(u['input_tokens']),'output':number(u['output_tokens']),'cached':0}


def openai_usage(r):
    u=r['usage'];details=u.get('input_tokens_details') or {}
    allowed={'cached_tokens','cache_write_tokens','cache_write_tokens_details'}
    if set(details)-allowed:raise ValueError('Unpriced input category')
    writes=details.get('cache_write_tokens_details') or {}
    if not isinstance(writes,dict) or set(writes)-{'ttl_12h_tokens','ttl_30m_tokens'}:
        raise ValueError('Unknown cache-write category')
    if number(details.get('cache_write_tokens',0)) or any(number(v) for v in writes.values()):
        raise ValueError('Unexpected cache writes in the tiny credential check')
    if r.get('service_tier','default')!='default':raise ValueError('Unexpected service tier')
    # OpenAI output_tokens already includes reasoning; do not charge it twice.
    return {'input':number(u['input_tokens']),'output':number(u['output_tokens']),
            'cached':number(details.get('cached_tokens',0))}


def gemini_usage(r):
    u=r['usage']
    if u.get('total_tool_use_tokens',0)!=0:raise ValueError('Unexpected hosted tools')
    # Gemini Interactions reports thought tokens separately from visible output.
    return {'input':number(u['total_input_tokens']),
        'output':number(u['total_output_tokens'])+number(u.get('total_thought_tokens',0)),
        'cached':number(u.get('total_cached_tokens',0))}


PROVIDERS=(
    Provider('Claude','claude-sonnet-5-5','ANTHROPIC_API_KEY','https://api.anthropic.com/v1/messages',
        Decimal('2'),Decimal('10'),Decimal('.1'),
        lambda n:{'model':'claude-sonnet-5-5','max_tokens':n,'messages':[{'role':'user','content':PROMPT}],
                  'service_tier':'standard_only'},
        lambda r:''.join(b['text'] for b in r.get('content',[]) if b['type']=='text'),anthropic_usage,
        lambda key:{'x-api-key':key,'anthropic-version':'2023-06-01'}),
    Provider('OpenAI','gpt-6.2-sol','OPENAI_API_KEY','https://api.openai.com/v1/responses',
        Decimal('2'),Decimal('10'),Decimal('.10'),
        lambda n:{'model':'gpt-6.2-sol','input':PROMPT,'max_output_tokens':n,'reasoning':{'effort':'low'},
                  'store':False,'service_tier':'default'},
        lambda r:''.join(c['text'] for item in r.get('output',[]) if item['type']=='message'
                        for c in item.get('content',[]) if c['type']=='output_text'),openai_usage,
        lambda key:{'Authorization':'Bearer '+key}),
    Provider('Gemini','gemini-4-hydrogen','GEMINI_API_KEY','https://generativelanguage.googleapis.com/v1beta/interactions',
        Decimal('1.5'),Decimal('7.5'),Decimal('.075'),
        lambda n:{'model':'gemini-4-hydrogen','input':PROMPT,'store':False,
                  'generation_config':{'thinking_level':'low','max_output_tokens':n}},
        lambda r:''.join(c['text'] for step in r.get('steps',[]) if step['type']=='model_output'
                        for c in step.get('content',[]) if c['type']=='text'),gemini_usage,
        lambda key:{'x-goog-api-key':key,'Api-Revision':'2026-05-20'}),
)
CATALOG={p.name.lower():p for p in PROVIDERS}


def price(provider,usage,limit=256):
    i,o,c=(number(usage[k]) for k in ('input','output','cached'))
    if i>8192 or o>limit or c>i:raise ValueError('Usage exceeds smoke reservation assumptions')
    return (Decimal(i-c)*provider.input_rate+Decimal(c)*provider.cached_rate+Decimal(o)*provider.output_rate)/1000000


class PilotBudget:
    def __init__(self,path=JOURNAL):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.parent.chmod(0o700)
        if self.path.is_symlink():raise ValueError('Budget path cannot be a symlink')
        with self.transaction() as data:
            if not data:data.update(authorization=AUTHORIZATION,requests=[])
            if data['authorization']!=AUTHORIZATION:raise ValueError('Existing authorization cannot be reset')

    @contextmanager
    def transaction(self):
        fd=os.open(str(self.path)+'.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'r+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            data=json.loads(self.path.read_text()) if self.path.exists() else {}
            yield data
            temporary=self.path.with_name(self.path.name+'.tmp-'+uuid.uuid4().hex)
            fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'w') as out:
                json.dump(data,out,indent=2);out.write('\n');out.flush();os.fsync(out.fileno())
            os.replace(temporary,self.path)
            directory=os.open(self.path.parent,os.O_RDONLY)
            try:os.fsync(directory)
            finally:os.close(directory)

    def reserve(self,identity,provider,request_hash):
        with self.transaction() as data:
            rows=data['requests']
            if any(r['settled_usd'] is None for r in rows):raise ValueError('Unresolved provider usage blocks new calls')
            if any(r['id']==identity for r in rows):raise ValueError('Attempt already consumed; no automatic retry')
            spent=sum((Decimal(r['settled_usd']) for r in rows),Decimal(0))
            smoke=sum((Decimal(r['settled_usd']) for r in rows if r['kind']=='credential-smoke'),Decimal(0))
            if spent+RESERVATION>PILOT_CAP or smoke+RESERVATION>SMOKE_CAP:raise ValueError('Budget reservation refused')
            rows.append({'id':identity,'kind':'credential-smoke','model':provider.model,'reserved_usd':str(RESERVATION),
                         'settled_usd':None,'request_sha256':request_hash,'opened_at':now()})

    def settle(self,identity,cost,usage):
        with self.transaction() as data:
            row=next(r for r in data['requests'] if r['id']==identity)
            if row['settled_usd'] is not None or cost<0 or cost>Decimal(row['reserved_usd']):
                raise ValueError('Invalid or exceeded settlement; keep reservation unresolved')
            row.update(settled_usd=str(cost),usage=usage,closed_at=now())

    def resolve_unsent_tls_failure(self,identity,evidence):
        """TLS verification fails before urllib transmits HTTP application data."""
        if evidence.get('error_type')!='SSLCertVerificationError' or evidence.get('phase')!='TLS-before-HTTP':
            raise ValueError('Only a proven pre-HTTP certificate failure can be released')
        with self.transaction() as data:
            row=next(r for r in data['requests'] if r['id']==identity)
            if row['settled_usd'] is not None or row['request_sha256']!=evidence['request_sha256']:
                raise ValueError('Reconciliation must match the unresolved request')
            row.update(settled_usd='0',usage=None,closed_at=now(),resolution=evidence)

    def summary(self):
        with self.transaction() as data:
            spent=sum((Decimal(r['settled_usd']) for r in data['requests'] if r['settled_usd'] is not None),Decimal(0))
            pending=sum((Decimal(r['reserved_usd']) for r in data['requests'] if r['settled_usd'] is None),Decimal(0))
            return {'pilot_cap_usd':str(PILOT_CAP),'settled_usd':str(spent),
                    'held_usd':str(pending),'available_usd':str(PILOT_CAP-spent-pending)}


def keys(path=KEY_FILE,*,required=None):
    values={}
    for line in Path(path).read_text().splitlines():
        match=re.match(r'^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$',line.strip())
        if match:values[match[1]]=match[2].strip().strip('"').strip("'")
    names={p.key_name for p in PROVIDERS} if required is None else set(required)
    if not names or not names<={p.key_name for p in PROVIDERS}:raise ValueError('Unknown required provider credentials')
    needed={name:values.get(name,'') for name in names}
    if not all(v and not v.startswith('your_') for v in needed.values()):raise ValueError('A required API key is missing')
    return needed


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def smoke(provider,key,budget,out,*,limit=256,attempt=1,send=None):
    body=provider.payload(limit)
    raw=json.dumps(body,separators=(',',':')).encode()
    if len(raw)>2048 or 'tools' in body:raise ValueError('Smoke request exceeds its approved scope')
    identity=f'key-smoke-v1:{provider.model}:{attempt}'
    budget.reserve(identity,provider,hashlib.sha256(raw).hexdigest())
    folder=Path(out)/provider.name.lower();folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    (folder/'request.json').write_bytes(raw)
    started=time.monotonic()
    if send is None:
        request=urllib.request.Request(provider.endpoint,raw,{'Content-Type':'application/json',**provider.headers(key)})
        context=ssl.create_default_context(cafile=certifi.where())
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=context),NoRedirect())
        try:
            with opener.open(request,timeout=60) as response:
                status=response.status;response_raw=response.read(2_000_000)
                request_id=response.headers.get('request-id') or response.headers.get('x-request-id')
        except urllib.error.HTTPError as error:
            status=error.code;response_raw=error.read(2_000_000);request_id=None
        except urllib.error.URLError as error:
            if isinstance(error.reason,ssl.SSLCertVerificationError):
                evidence={'error_type':'SSLCertVerificationError','phase':'TLS-before-HTTP',
                    'request_sha256':hashlib.sha256(raw).hexdigest(),'recorded_at':now()}
                (folder/'failure.json').write_text(json.dumps(evidence,indent=2)+'\n')
                budget.resolve_unsent_tls_failure(identity,evidence)
                raise RuntimeError('Local TLS verification failed before the HTTP request was sent') from None
            raise
    else:status,response_raw,request_id=send(provider,raw)
    elapsed=time.monotonic()-started
    # Headers are never persisted. Raw bodies are private; redact a key if an API echoes it.
    (folder/'response.json').write_bytes(response_raw.replace(key.encode(),b'[REDACTED]'))
    if status!=200:raise RuntimeError(f'{provider.name}: HTTP {status}; no retry; reservation held pending reconciliation')
    response=json.loads(response_raw)
    usage=provider.usage(response);cost=price(provider,usage,limit)
    budget.settle(identity,cost,usage)
    text=provider.output(response).strip()
    result={'provider':provider.name,'requested_model':provider.model,'returned_model':response.get('model'),
        'http_status':status,'authentication_accepted':True,'reply_ok':text=='OK','reply':text,
        'status':response.get('status',response.get('stop_reason')),'usage':usage,
        'estimated_usage_usd':str(cost),'elapsed_seconds':elapsed,'request_id':request_id or response.get('id')}
    # Successful API responses can also echo credentials in text or metadata.
    # Redact the serialized result, not only the raw receipt, before any export.
    return json.loads(json.dumps(result).replace(key,'[REDACTED]'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--provider',choices=['all',*CATALOG],default='all')
    parser.add_argument('--attempt',type=int,choices=[1,2],default=1)
    parser.add_argument('--limit',type=int,choices=[256,512],default=256)
    args=parser.parse_args()
    providers=PROVIDERS if args.provider=='all' else [CATALOG[args.provider]]
    if not args.live:
        print(json.dumps({'kind':'dry-run','providers':[p.model for p in providers],
            'prompt':PROMPT,'output_limit':args.limit,'smoke_subcap_usd':str(SMOKE_CAP),
            'pilot_cap_usd':str(PILOT_CAP),'external_requests':0},indent=2));return
    credentials=keys();budget=PilotBudget()
    out=PRIVATE/'key-smoke'/datetime.now(ZoneInfo('America/Los_Angeles')).strftime('%Y%m%d-%H%M%S')
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    rows=[]
    try:
        for provider in providers:
            print(json.dumps({'starting':provider.name,'model':provider.model}),flush=True)
            row=smoke(provider,credentials[provider.key_name],budget,out,limit=args.limit,attempt=args.attempt)
            rows.append(row);print(json.dumps(row),flush=True)
    finally:
        summary={'kind':'credential-connectivity-only','at':now(),'results':rows,'budget':budget.summary(),
            'tool_calls':0,'full_workflow_tested':False}
        (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
        print(json.dumps({'summary':str(out/'summary.json'),'budget':summary['budget']}),flush=True)


if __name__=='__main__':main()
