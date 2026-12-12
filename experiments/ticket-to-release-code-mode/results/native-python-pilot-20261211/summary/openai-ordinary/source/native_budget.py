"""Durable per-request reservations extending the existing five-dollar pilot journal."""
from decimal import Decimal
from pathlib import Path
import hashlib
import json
import ssl
import time
import urllib.error
import urllib.request
import uuid
import certifi
from credential_smoke import PilotBudget,PILOT_CAP,NoRedirect,now,number,openai_usage,anthropic_usage,clone,CATALOG

# Preflight operational bounds; API vendors do not offer a per-request dollar cap.
# Reserve 200k uncached input tokens and the entire configured output allowance.
# Byte bound is an additional guard, not a claim that bytes equal model tokens.
MAX_INPUT=200000
MAX_BODY=90000
MAX_REQUESTS=32


def usage_for(provider,r):
    parsers={'claude':anthropic_usage,'openai':openai_usage,'gemini':gemini_usage}
    return parsers[provider.name.lower()](r)


def gemini_usage(r):
    u=r['usage']
    if any(x.get('count',0) for x in u.get('grounding_metadata',[])):raise ValueError('Unpriced grounding')
    value={'input':number(u['total_input_tokens']),
        'output':number(u['total_output_tokens'])+number(u.get('total_thought_tokens',0)),
        'cached':number(u.get('total_cached_tokens',0))}
    # Tool-use prompt tokens, when reported, are part of the input count.
    # Check the complete decomposition instead of charging them twice.
    if number(u['total_tokens'])!=value['input']+value['output']:raise ValueError('Unexplained Gemini tokens')
    return value


def charge(provider,u,limit):
    i,o,c=(number(u[k]) for k in ('input','output','cached'))
    if i>MAX_INPUT or o>limit or c>i:raise ValueError('Usage exceeds reserved assumptions')
    return (Decimal(i-c)*provider.input_rate+Decimal(c)*provider.cached_rate+Decimal(o)*provider.output_rate)/1000000


class NativeBudget(PilotBudget):
    def open_task(self,identity,provider,source_hash,kind,evidence_kind='fixture-provider'):
        if evidence_kind not in {'actual-provider','fixture-provider'}:raise ValueError('Invalid evidence kind')
        allowed_smoke={'tool-smoke:'+p.model for p in CATALOG.values()}
        allowed_workflow={f'workflow:{p.model}:{w}:{m}' for p in CATALOG.values() for w in ['summary','coding'] for m in ['ordinary','code']}
        allowed={'tool-smoke':allowed_smoke,'workflow':allowed_workflow}
        if kind not in allowed or identity not in allowed[kind] or provider.model not in identity:
            raise ValueError('Task is outside the approved pilot matrix')
        with self.transaction() as data:
            if any(r['settled_usd'] is None for r in data['requests']):raise ValueError('Unresolved usage')
            tasks=data.setdefault('native_tasks',[])
            if any(t['id']==identity for t in tasks):raise ValueError('Task attempt already consumed')
            if any(t['status']=='open' for t in tasks):raise ValueError('Another task is still open')
            tasks.append({'id':identity,'model':provider.model,'source_sha256':source_hash,'kind':kind,'evidence_kind':evidence_kind,'status':'open','opened_at':now()})
    def reserve_native(self,task,provider,body,limit):
        raw=json.dumps(body,separators=(',',':')).encode()
        if len(raw)>MAX_BODY:raise ValueError('Request exceeds preflight byte limit')
        if type(limit) is not int or not 1<=limit<=8192:raise ValueError('Invalid output ceiling')
        cost=(Decimal(MAX_INPUT)*provider.input_rate+Decimal(limit)*provider.output_rate)/1000000
        with self.transaction() as data:
            current=next(t for t in data['native_tasks'] if t['id']==task)
            if current['status']!='open' or current['model']!=provider.model:raise ValueError('Task is not open for this model')
            rows=data['requests']
            if any(r['settled_usd'] is None for r in rows):raise ValueError('Unresolved usage blocks all providers')
            if sum(r.get('task_id')==task for r in rows)>=MAX_REQUESTS:raise ValueError('Task request limit')
            spent=sum((Decimal(r['settled_usd']) for r in rows),Decimal(0))
            if spent+cost>PILOT_CAP:raise ValueError('Remaining budget cannot cover full next-request reservation')
            identity=task+':'+uuid.uuid4().hex
            rows.append({'id':identity,'task_id':task,'kind':current['kind'],'model':provider.model,'reserved_usd':str(cost),
                'settled_usd':None,'request_sha256':hashlib.sha256(raw).hexdigest(),'opened_at':now(),
                'max_input_tokens':MAX_INPUT,'max_output_tokens':limit,'body_bytes':len(raw)})
            return identity,raw
    def close_task(self,task,status):
        with self.transaction() as data:
            current=next(t for t in data['native_tasks'] if t['id']==task)
            if current['status']!='open':raise ValueError('Task already closed')
            current.update(status=status,closed_at=now())
    def export(self):
        with self.transaction() as data:return clone(data)


BASELINE={
    'key-smoke-v1:claude-sonnet-5-5:1':'0',
    'key-smoke-v1:claude-sonnet-5-5:2':'0.000076',
    'key-smoke-v1:gpt-6.2-sol:2':'0.000072',
    'key-smoke-v1:gemini-4-hydrogen:2':'0.0000735',
}


def validate_baseline(data):
    from credential_smoke import AUTHORIZATION
    if data.get('authorization')!=AUTHORIZATION:raise ValueError('Existing authorization is required')
    rows=data.get('requests',[])
    if len({r['id'] for r in rows})!=len(rows):raise ValueError('Duplicate journal rows')
    for identity,cost in BASELINE.items():
        found=[r for r in rows if r['id']==identity]
        if len(found)!=1 or found[0].get('settled_usd')!=cost or found[0].get('kind')!='credential-smoke':
            raise ValueError('Prior paid checks and consumed attempts must remain in the journal')


class LiveNativeBudget(NativeBudget):
    """Live mode must extend the existing ledger; it cannot initialize an allowance."""
    def __init__(self,path=None):
        from credential_smoke import JOURNAL
        self.path=Path(path if path is not None else JOURNAL)
        if not self.path.is_file() or self.path.is_symlink() or not self.path.stat().st_size:
            raise ValueError('The existing live budget journal is missing or empty')
        with self.transaction() as data:validate_baseline(data)


class NativeTransport:
    def __init__(self,provider,key,budget,task,out,send=None):
        self.provider,self.key,self.budget,self.task,self.out=provider,key,budget,task,out
        self.sender=send;self.index=0;self.out.mkdir(parents=True,exist_ok=True)
    def safe(self,value):return json.loads(json.dumps(value).replace(self.key,'[REDACTED-KEY]')) if self.key else value
    def send(self,body,limit):
        identity,raw=self.budget.reserve_native(self.task,self.provider,body,limit)
        self.index+=1;folder=self.out/f'{self.index:03d}';folder.mkdir(exist_ok=False)
        (folder/'request.json').write_bytes(raw)
        started=time.monotonic()
        receipt={'journal_id':identity,'request_sha256':hashlib.sha256(raw).hexdigest(),'model':self.provider.model,
            'transport_kind':'fixture-provider' if self.sender else 'actual-provider','endpoint':self.provider.endpoint}
        try:
            if self.sender:
                status,response,request_id=self.sender(body)
                response_raw=json.dumps(response).encode()
            else:
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),
                    urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
                req=urllib.request.Request(self.provider.endpoint,raw,{'Content-Type':'application/json',**self.provider.headers(self.key)})
                try:
                    with opener.open(req,timeout=240) as r:
                        status=r.status;response_raw=r.read(4_000_001);request_id=r.headers.get('request-id') or r.headers.get('x-request-id')
                except urllib.error.HTTPError as error:
                    status=error.code;response_raw=error.read(4_000_001);request_id=error.headers.get('request-id') or error.headers.get('x-request-id')
            # Preserve the exact response as received, excluding a credential echo.
            cleaned=response_raw.replace(self.key.encode(),b'[REDACTED-KEY]') if self.key else response_raw
            (folder/'response.json').write_bytes(cleaned)
            receipt.update(status=status,provider_request_id=request_id,elapsed_ms=(time.monotonic()-started)*1000,
                response_sha256=hashlib.sha256(cleaned).hexdigest())
            if len(response_raw)>4_000_000:raise ValueError('Oversized response; usage unresolved')
            response=json.loads(cleaned)
            if status!=200:raise ValueError('Provider HTTP error; usage unresolved')
            usage=usage_for(self.provider,response);cost=charge(self.provider,usage,limit)
            self.budget.settle(identity,cost,usage)
            receipt.update(usage=usage,estimated_usd=str(cost))
            return response
        except Exception as error:
            receipt['error_type']=type(error).__name__
            # Never print raw exceptions containing request headers or credentials.
            raise RuntimeError('Native request failed; inspect saved receipt and budget before another call') from None
        finally:
            receipt.setdefault('elapsed_ms',(time.monotonic()-started)*1000)
            (folder/'receipt.json').write_text(json.dumps(self.safe(receipt),indent=2)+'\n')
