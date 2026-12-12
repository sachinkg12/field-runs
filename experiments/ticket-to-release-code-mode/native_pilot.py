"""Opt-in, bounded three-provider Python pilot using the existing MCP applications."""
import argparse
import asyncio
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import time
import uuid
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from app.core import JsonRecorder
from clients.adapters import LocalExecutor,McpGateway
from clients.contracts import Definition
from clients.runner import AgentRunner
from clients.strategies import DirectStrategy,CodeStrategy,StrategyRegistry
from credential_smoke import CATALOG,keys,JOURNAL,AUTHORIZATION
from native_models import NativeModel
from native_budget import NativeBudget,LiveNativeBudget,NativeTransport
from native_audit import audit
from reproduce import hashes,snapshot
from transport import ROOT,BACKEND,RUNTIME,request,save,services
from live_study import execution,lines
from workload_jobs import WORKLOAD_JOBS


class FixtureSender:
    """Prepared native replies test wiring only, never measured model capability."""
    def __init__(self,provider,scenario):self.provider,self.scenario=provider,scenario
    def __call__(self,body):
        self.scenario.reply_body=body
        blocks=self.scenario.reply();identity=uuid.uuid4().hex
        native=FIXTURE_ENCODERS[self.provider.name.lower()](blocks,identity)
        return 200,{'model':self.provider.model,**native},'fixture-'+identity


def claude_fixture(bs,i):
    return {'id':'msg_prepared_'+i,'content':[{'type':'thinking','thinking':'','signature':'fixture-signature'}]+bs,
        'stop_reason':'tool_use' if any(b['type']=='tool_use' for b in bs) else 'end_turn',
        'usage':{'input_tokens':100,'output_tokens':100}}


def openai_fixture(bs,i):
    output=[{'type':'reasoning','id':'reason_'+i,'encrypted_content':'fixture-opaque-'+i}]
    for b in bs:
        if b['type']=='tool_use':output.append({'type':'function_call','id':'fc_'+b['id'],'call_id':b['id'],'name':b['name'],'arguments':json.dumps(b['input']),'status':'completed'})
        else:output.append({'type':'message','id':'m_'+i,'role':'assistant','content':[{'type':'output_text','text':b['text'],'annotations':[]}],'status':'completed'})
    return {'id':'resp_prepared_'+i,'status':'completed','output':output,'service_tier':'default',
        'usage':{'input_tokens':100,'output_tokens':100,'input_tokens_details':{'cached_tokens':0}}}


def gemini_fixture(bs,i):
    steps=[{'type':'thought','signature':'fixture-opaque-'+i}]
    for b in bs:
        if b['type']=='tool_use':steps.append({'type':'function_call','id':b['id'],'name':b['name'],'arguments':b['input']})
        else:steps.append({'type':'model_output','content':[{'type':'text','text':b['text']}]})
    return {'id':'prepared_'+i,'status':'requires_action' if any(b['type']=='tool_use' for b in bs) else 'completed',
        'steps':steps,'usage':{'total_input_tokens':100,'total_output_tokens':50,'total_thought_tokens':50,
                             'total_tokens':200,'total_cached_tokens':0,'total_tool_use_tokens':0}}


FIXTURE_ENCODERS={'claude':claude_fixture,'openai':openai_fixture,'gemini':gemini_fixture}


async def agent(token,mode,spec,model,out,root):
    headers={'x-task-token':token}
    if root:headers['x-execution-id']=root
    async with Client(StreamableHttpTransport(BACKEND+'/mcp',headers=headers),timeout=300) as mcp:
        gateway=McpGateway(mcp)
        registry=StrategyRegistry([DirectStrategy(gateway),CodeStrategy(gateway,LocalExecutor(RUNTIME,token),
            spec.task_options.get('code_description'),spec.task_options.get('code_schema'))])
        strategy=registry.select(mode)
        tools=await strategy.definitions();backend=await gateway.definitions()
        save(out/'tool-definitions.json',[{'name':d.name,'description':d.description,'input_schema':d.schema} for d in tools])
        save(out/'backend-tool-definitions.json',[{'name':d.name,'description':d.description,'input_schema':d.schema} for d in backend])
        return await AgentRunner(model,strategy,max_turns=32,recorder=JsonRecorder(out/'client-events.jsonl')).run(spec.task)


class LegacyWorkflowProfile:
    protocol='native-python-v1'

    def check(self,live,replacement):
        if replacement and not live:raise ValueError('A replacement needs the explicit live grant')

    def job(self,workload,mode):return WORKLOAD_JOBS[workload]
    def budget(self,out,live):return LiveNativeBudget() if live else NativeBudget(out/'fixture-budget.json')
    def identity(self,p,workload,mode,replacement):
        original=f'workflow:{p.model}:{workload}:{mode}'
        return (original+':replacement-1' if replacement else original),original
    def config(self):return {}
    def sender(self,p,scenario,live):return None if live else FixtureSender(p,scenario)
    def credential(self,p):return keys(required=(p.key_name,))[p.key_name]
    def transport(self,p,transport,out):return transport
    def audit(self,out):return audit(out)
    def display(self,result):return {k:v for k,v in result.items() if k not in {'draft'}}


def workflow(provider,workload,mode,out,*,live=False,replacement=False,profile=None):
    out=Path(out).resolve()
    if out.exists():raise ValueError('Output already exists; never overwrite an attempt')
    profile=profile or LegacyWorkflowProfile();profile.check(live,replacement)
    spec=profile.job(workload,mode);p=CATALOG[provider]
    key=profile.credential(p) if live else ''
    producing=hashes()
    source_hash=hashlib.sha256(json.dumps(producing,sort_keys=True).encode()).hexdigest()
    out.mkdir(parents=True);snapshot(out,producing)
    budget=profile.budget(out,live)
    task,original_task=profile.identity(p,workload,mode,replacement)
    budget.open_task(task,p,source_hash,'workflow','actual-provider' if live else 'fixture-provider')
    error=None;started=time.monotonic();client_ms=0
    try:
        with services(out/'services',workload) as running:
            token=request(BACKEND+'/_runs',{'require_execution':True},running.control)['task_token']
            initial=request(BACKEND+'/_state/'+token,control=running.control)
            save(out/'initial-repository.json',{'head':initial['head'],'tree_digest':initial['tree_digest']});spec.initial(out,initial)
            root=str(uuid.uuid4()) if mode=='ordinary' else None
            config={'kind':'actual-provider' if live else 'fixture-provider','task_id':task,'provider':provider,
                'client':'python','workload':workload,'mode':mode,'task':spec.task,'system':spec.system,'output_limit':spec.model_options['max_tokens'],
                'source_sha256':producing,'approval_policy':'withheld' if live else 'fixture','task_fingerprint':hashlib.sha256(token.encode()).hexdigest(),
                'ordinary_execution_id':root,'java_build':None,'require_execution':True,'protocol':profile.protocol,
                **profile.config(),**({'replacement_for':original_task} if replacement else {})}
            sender=profile.sender(p,spec.scenario(token,mode,running.control,out),live)
            transport=NativeTransport(p,key,budget,task,out/'native-requests',send=sender)
            transport=profile.transport(p,transport,out)
            model=NativeModel(p,spec.system,config['output_limit'],transport)
            if root:execution(token,root,'open')
            client_start=time.monotonic()
            try:
                result=asyncio.run(agent(token,mode,spec,model,out,root));save(out/'client.json',result)
            except Exception as failure:
                error=type(failure).__name__;save(out/'client-error.json',{'type':error,'message':str(failure)[:300]})
            client_ms=(time.monotonic()-client_start)*1000
            config['tool_definitions']=json.loads((out/'tool-definitions.json').read_text())
            config['backend_tool_definitions']=json.loads((out/'backend-tool-definitions.json').read_text());save(out/'configuration.json',config)
            running.stop('runtime');runtime=lines(out/'services/runtime/execution-events.jsonl');save(out/'runtime-executions.json',runtime)
            known={r['execution_id'] for r in runtime if r['task_fingerprint']==config['task_fingerprint']}
            if root:known.add(root)
            for identity in known:execution(token,identity,'close')
            state=request(BACKEND+'/_state/'+token,control=running.control)
            for identity,status in state['state']['executions'].items():
                if status!='closed':execution(token,identity,'close')
            state=request(BACKEND+'/_state/'+token,control=running.control);save(out/'state.json',state)
            backend=out/'services/backend'/token;wire=backend/'mcp-calls.jsonl'
            (out/'mcp-calls.jsonl').write_bytes(wire.read_bytes() if wire.exists() else b'');spec.collect(out,backend,state)
        if hashes()!=producing:raise RuntimeError('Sources changed during run')
    except Exception:
        error=error or 'HarnessError'
        raise
    finally:
        budget.close_task(task,'failed' if error else 'finished')
        save(out/'budget-journal.json',budget.export())
        save(out/'execution.json',{'client_returncode':1 if error else 0,'client_elapsed_ms':client_ms,
            'total_elapsed_ms':(time.monotonic()-started)*1000})
    result=profile.audit(out);save(out/'result.json',result)
    print(json.dumps(profile.display(result)),flush=True)
    return result


class SmokeScenario:
    def __init__(self):self.index=0
    def reply(self):
        self.index+=1
        return [{'type':'tool_use','id':'probe1','name':'lookup_probe','input':{'name':'probe'}}] if self.index==1 else [{'type':'text','text':'FIELD-RUNS-7319'}]


class SmokeStrategy:
    async def definitions(self):return [Definition('lookup_probe','Read the test value for a named probe.',{'type':'object','properties':{'name':{'type':'string'}},'required':['name'],'additionalProperties':False})]
    async def dispatch(self,name,args):
        if name!='lookup_probe' or args!={'name':'probe'}:raise ValueError('Unexpected probe call')
        return {'value':'FIELD-RUNS-7319'}


def smoke(provider,out,*,live=False):
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False);p=CATALOG[provider]
    producing=hashes();snapshot(out,producing)
    budget=LiveNativeBudget() if live else NativeBudget(out/'fixture-budget.json');task='tool-smoke:'+p.model
    budget.open_task(task,p,hashlib.sha256(json.dumps(producing,sort_keys=True).encode()).hexdigest(),'tool-smoke','actual-provider' if live else 'fixture-provider')
    transport=NativeTransport(p,keys()[p.key_name] if live else '',budget,task,out/'native-requests',
        send=None if live else FixtureSender(p,SmokeScenario()))
    error=None;result=None
    try:
        result=asyncio.run(AgentRunner(NativeModel(p,'Use the provided lookup tool. Do not guess its result.',512,transport),
            SmokeStrategy(),max_turns=3,recorder=JsonRecorder(out/'client-events.jsonl')).run('Look up the probe named probe, then reply with only its value.'))
        events=lines(out/'client-events.jsonl')
        assert len([e for e in events if e['event']=='tool-result'])==1 and result['final'].strip()=='FIELD-RUNS-7319'
    except Exception as failure:error=type(failure).__name__
    finally:
        budget.close_task(task,'failed' if error else 'finished');save(out/'budget-journal.json',budget.export())
    report={'provider':provider,'model':p.model,'passed':error is None,'error_type':error,'kind':'actual-provider' if live else 'fixture-provider',
        'estimated_usd':str(sum(Decimal(r['settled_usd']) for r in budget.export()['requests'] if r.get('task_id')==task and r['settled_usd'] is not None)),
        'budget':budget.summary()}
    save(out/'result.json',report);print(json.dumps(report),flush=True)
    if error:raise RuntimeError('Tool smoke failed; preserve evidence and stop')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',choices=['smoke','workflow']);p.add_argument('--provider',choices=CATALOG,required=True)
    p.add_argument('--mode',choices=['ordinary','code'],default='ordinary');p.add_argument('--workload',choices=WORKLOAD_JOBS,default='summary')
    p.add_argument('--out',type=Path,required=True);p.add_argument('--live',action='store_true')
    p.add_argument('--replacement',action='store_true',help='Only the explicitly approved GPT ordinary coding replacement')
    a=p.parse_args()
    if a.job=='smoke':smoke(a.provider,a.out,live=a.live)
    else:workflow(a.provider,a.workload,a.mode,a.out,live=a.live,replacement=a.replacement)


if __name__=='__main__':main()
