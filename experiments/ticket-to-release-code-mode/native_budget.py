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
    parsers={'claude':anthropic_workflow_usage,'openai':openai_workflow_usage,'gemini':gemini_usage}
    return parsers[provider.name.lower()](r)


WRITE_RATES={'gpt-6.2-sol':{'write_30m':Decimal('2.5'),'write_12h':Decimal('5')},
             'claude-sonnet-5-5':{'write_5m':Decimal('2.5'),'write_1h':Decimal('4')}}


def anthropic_workflow_usage(response):
    """Claude's input count excludes its separately reported cache reads/writes."""
    usage=response['usage']
    if not isinstance(usage,dict):raise ValueError('Invalid Claude usage')
    known={'input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens',
           'cache_creation','server_tool_use','service_tier','inference_geo','speed','output_tokens_details'}
    if set(usage)-known:raise ValueError('Unknown Claude usage category')
    # Keep the tiny credential check strict; reuse its price-modifier validation
    # with a separate copy, without altering the saved response.
    plain={**usage,'cache_creation_input_tokens':0,'cache_read_input_tokens':0,'cache_creation':{}}
    base=anthropic_usage({'usage':plain})
    details=usage.get('output_tokens_details',{})
    if not isinstance(details,dict) or set(details)-{'thinking_tokens'}:
        raise ValueError('Unknown Claude output breakdown')
    if number(details.get('thinking_tokens',0))>base['output']:
        raise ValueError('Claude thinking count exceeds inclusive output total')
    read=number(usage.get('cache_read_input_tokens',0))
    created=number(usage.get('cache_creation_input_tokens',0))
    breakdown=usage.get('cache_creation',{})
    if not isinstance(breakdown,dict) or set(breakdown)-{'ephemeral_5m_input_tokens','ephemeral_1h_input_tokens'}:
        raise ValueError('Unknown Claude cache lifetime')
    short=number(breakdown.get('ephemeral_5m_input_tokens',0))
    long=number(breakdown.get('ephemeral_1h_input_tokens',0))
    if short+long!=created:raise ValueError('Incomplete Claude cache-write lifetime accounting')
    value={'input':base['input']+read+created,'output':base['output'],'cached':read}
    if created:value.update(write_5m=short,write_1h=long)
    return value


def openai_workflow_usage(r):
    u=r['usage']
    if set(u)-{'input_tokens','output_tokens','total_tokens','input_tokens_details','output_tokens_details'}:
        raise ValueError('Unknown OpenAI usage category')
    output_details=u.get('output_tokens_details',{})
    if not isinstance(output_details,dict) or set(output_details)-{'reasoning_tokens'}:
        raise ValueError('Unknown OpenAI output breakdown')
    if number(output_details.get('reasoning_tokens',0))>number(u['output_tokens']):
        raise ValueError('OpenAI reasoning count exceeds inclusive output total')
    if 'total_tokens' in u and number(u['total_tokens'])!=number(u['input_tokens'])+number(u['output_tokens']):
        raise ValueError('Invalid OpenAI token total')
    details=u['input_tokens_details'];writes=details.get('cache_write_tokens_details') or {}
    if set(details)-{'cached_tokens','cache_write_tokens','cache_write_tokens_details'} or set(writes)-{'ttl_12h_tokens','ttl_30m_tokens'}:
        raise ValueError('Unknown input price category')
    written=number(details.get('cache_write_tokens',0))
    if not written:return openai_usage(r)
    if r.get('service_tier','default')!='default':raise ValueError('Unexpected service tier')
    short=number(writes['ttl_30m_tokens']);long=number(writes['ttl_12h_tokens'])
    if short+long!=written:raise ValueError('Incomplete cache-write lifetime accounting')
    value={'input':number(u['input_tokens']),'output':number(u['output_tokens']),
        'cached':number(details['cached_tokens']),'write_30m':short,'write_12h':long}
    if value['cached']+written>value['input'] or number(u['total_tokens'])!=value['input']+value['output']:
        raise ValueError('Invalid input/output decomposition')
    return value


def reservation_input_rate(provider):
    return max([provider.input_rate,*WRITE_RATES.get(provider.model,{}).values()])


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
    rates=WRITE_RATES.get(provider.model,{})
    if set(u)-{'input','output','cached',*rates}:raise ValueError('Unpriced usage category')
    writes={k:number(u.get(k,0)) for k in rates};written=sum(writes.values())
    if i>MAX_INPUT or o>limit or c+written>i:raise ValueError('Usage exceeds reserved assumptions')
    return (Decimal(i-c-written)*provider.input_rate+Decimal(c)*provider.cached_rate+Decimal(o)*provider.output_rate+
        sum((Decimal(v)*rates[k] for k,v in writes.items()),Decimal(0)))/1000000


REPLACEMENT_GRANTS={
    'workflow:gpt-6.2-sol:coding:ordinary:replacement-1':{
        'original':'workflow:gpt-6.2-sol:coding:ordinary',
        'instruction':'2026-12-11: Run one replacement within $5',
    }
}


class NativeBudget(PilotBudget):
    def open_task(self,identity,provider,source_hash,kind,evidence_kind='fixture-provider'):
        if evidence_kind not in {'actual-provider','fixture-provider'}:raise ValueError('Invalid evidence kind')
        allowed_smoke={'tool-smoke:'+p.model for p in CATALOG.values()}
        allowed_workflow={f'workflow:{p.model}:{w}:{m}' for p in CATALOG.values() for w in ['summary','coding'] for m in ['ordinary','code']}
        allowed={'tool-smoke':allowed_smoke,'workflow':allowed_workflow|set(REPLACEMENT_GRANTS)}
        if kind not in allowed or identity not in allowed[kind] or provider.model not in identity:
            raise ValueError('Task is outside the approved pilot matrix')
        with self.transaction() as data:
            if any(r['settled_usd'] is None for r in data['requests']):raise ValueError('Unresolved usage')
            tasks=data.setdefault('native_tasks',[])
            if any(t['id']==identity for t in tasks):raise ValueError('Task attempt already consumed')
            if any(t['status']=='open' for t in tasks):raise ValueError('Another task is still open')
            grant=REPLACEMENT_GRANTS.get(identity)
            if grant:
                original=next(t for t in tasks if t['id']==grant['original'])
                if kind!='workflow' or evidence_kind!='actual-provider' or original['status']!='failed' or original['model']!=provider.model:
                    raise ValueError('Replacement does not match a failed approved task')
            tasks.append({'id':identity,'model':provider.model,'source_sha256':source_hash,'kind':kind,'evidence_kind':evidence_kind,'status':'open','opened_at':now(),
                **({'replaces':grant['original'],'replacement_instruction':grant['instruction']} if grant else {})})
    def reserve_native(self,task,provider,body,limit):
        raw=json.dumps(body,separators=(',',':')).encode()
        if len(raw)>MAX_BODY:raise ValueError('Request exceeds preflight byte limit')
        if type(limit) is not int or not 1<=limit<=8192:raise ValueError('Invalid output ceiling')
        cost=(Decimal(MAX_INPUT)*reservation_input_rate(provider)+Decimal(limit)*provider.output_rate)/1000000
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
