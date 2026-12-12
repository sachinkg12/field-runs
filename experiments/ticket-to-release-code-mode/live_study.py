"""Explicitly budgeted, single-attempt live pilot; defaults to provider-free rehearsal."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import threading
import time
import urllib.request
import uuid

from app.core import sha
from app.repository import MemoryRepository
from app.tools import PATHS, TICKET
from app.verification import ContainerRunner, PythonVerifier, JavaVerifier
from clients.adapters import McpGateway, LocalExecutor
from clients.strategies import DirectStrategy, CodeStrategy, StrategyRegistry
from live_audit import audit, lines
from live_budget import BudgetJournal, LIVE_OPTIONS
from live_gateway import AnthropicTransport, RecordingGateway, ProviderResponse, Endpoint
from reproduce import hashes, snapshot
from build import build_java,class_hashes
from transport import ROOT, BACKEND, RUNTIME, request, save, services
from workload_jobs import WORKLOAD_JOBS

PRIVATE=ROOT.parents[1]/'.private/ticket-to-release-code-mode'
BUDGET=PRIVATE/'initial-388.sqlite3'
KEY_FILE=ROOT.parents[1]/'.private/code-mode-tool-permissions/.env'
TASKS=('python-ordinary','python-code')
ATTEMPT_PROFILES={
    'initial':{},
    'replacement-ordinary':{
        'task_id':'python-ordinary-replacement-1','client':'python','mode':'ordinary',
        'additional_ceiling_usd':'3.59',
        'instruction':'Go ahead and run the replacement ordinary task within the remaining $3.59. Then compare ordinary and Code Mode in a table showing cost, tokens, run time, tool calls and correctness.'}}
SPRING_INSTRUCTION='Run the same task in Spring AI in both modes and compare all four runs within the remaining budget.'
for mode in ['ordinary','code']:
    ATTEMPT_PROFILES['spring-'+mode]={'task_id':'spring-ai-'+mode+'-1','client':'spring-ai','mode':mode,
        'additional_ceiling_usd':'3.247210','instruction':SPRING_INSTRUCTION,
        'task_group':['spring-ai-ordinary-1','spring-ai-code-1']}
REPEAT_INSTRUCTION='Repeat coding in all four configurations and rerun the original summary task on current code within the remaining USD 2.58.'
REPEAT_TASKS=[f'round2-{workload}-{client}-{mode}' for workload in ['coding','summary']
              for client in ['python','spring-ai'] for mode in ['ordinary','code']]
for workload in ['coding','summary']:
    for client in ['python','spring-ai']:
        for mode in ['ordinary','code']:
            name=f'round2-{workload}-{client}-{mode}'
            ATTEMPT_PROFILES[name]={'task_id':name,'client':client,'mode':mode,'workload':workload,
                'additional_ceiling_usd':'2.58','instruction':REPEAT_INSTRUCTION,'task_group':REPEAT_TASKS,'preflight':True}


def execution(token, identity, action):
    payload=json.dumps({'execution_id':identity,'action':action}).encode()
    req=urllib.request.Request(BACKEND+'/_execution',payload,
        {'Content-Type':'application/json','x-task-token':token})
    with urllib.request.urlopen(req,timeout=170) as response:return json.load(response)


async def definitions(token,mode,options=None):
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport
    async with Client(StreamableHttpTransport(BACKEND+'/mcp',headers={'x-task-token':token})) as client:
        gateway=McpGateway(client)
        options=options or {}
        strategy=StrategyRegistry([DirectStrategy(gateway),CodeStrategy(gateway,LocalExecutor(RUNTIME,token),
            options.get('code_description'),options.get('code_schema'))]).select(mode)
        return [{'name':x.name,'description':x.description,'input_schema':x.schema} for x in await strategy.definitions()]


def load_key():
    # Parse only this one configured value. Never source a shell file or export it.
    values={}
    for line in KEY_FILE.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            k,v=line.removeprefix('export ').split('=',1)
            values[k.strip()]=v.strip().strip('"').strip("'")
    key=values.get('ANTHROPIC_API_KEY','')
    if not key or key.startswith('your-'):raise ValueError('The configured provider key is missing')
    return key


class FixtureTransport:
    kind='fixture-provider'
    def __init__(self,scenario,reasoning=False):self.scenario,self.reasoning=scenario,reasoning
    def send(self,body):
        self.scenario.reply_body=json.loads(body)
        content=self.scenario.reply()
        content=[{**b,'caller':{'type':'direct'}} if b['type']=='tool_use' else b for b in content]
        if self.reasoning:
            content=[{'type':'thinking','thinking':'','signature':'ZmllbGRydW5zLXNpZ25lZC10aGlua2luZy1maXh0dXJl'}]+content
        value={'id':'msg_prepared_'+uuid.uuid4().hex,'type':'message','role':'assistant',
            'model':LIVE_OPTIONS['model'],'content':content,
            'stop_reason':'tool_use' if any(b['type']=='tool_use' for b in content) else 'end_turn',
            'stop_sequence':None,'usage':{'input_tokens':100,'output_tokens':100}}
        return ProviderResponse(200,json.dumps(value).encode(),'fixture-'+uuid.uuid4().hex)

    def count(self,body):return ProviderResponse(200,b'{"input_tokens":1000}','fixture-count-'+uuid.uuid4().hex)


def external_verification(files):
    runner=ContainerRunner();repository=MemoryRepository(files)
    results=[v.verify(repository) for v in [PythonVerifier(runner),JavaVerifier(runner)]]
    from audit import digest
    return {'tree_digest':digest(files),'passed':all(v['passed'] for v in results),'results':results}


def command(client,job):
    commands={'python':[str(ROOT/'.venv/bin/python'),'python_client.py',str(job)],
        'spring-ai':['java','-cp',str(ROOT/'java/target/classes')+os.pathsep+
            (ROOT/'java/target/classpath.txt').read_text().strip(),'dev.fieldruns.release.Main',str(job)]}
    return commands[client]


def spring_wire_definitions(tools):
    # The pinned Spring AI SDK represents the top-level input schema with
    # type/properties/required. The MCP server still validates the full schema.
    return [{**tool,'input_schema':{k:v for k,v in tool['input_schema'].items()
                                  if k in {'type','properties','required'} and not (k=='required' and not v)}} for tool in tools]


DEFINITION_ENCODERS={'python':lambda tools:tools,'spring-ai':spring_wire_definitions}


def run(out,mode,*,live=False,client='python',attempt='initial',fixture_reasoning=False,workload='coding',preflight=False):
    out=Path(out).resolve()
    if out.exists():raise ValueError('Use a new output folder; attempts cannot be overwritten')
    if live and fixture_reasoning:raise ValueError('Fixture reasoning cannot be used in a paid run')
    profile=ATTEMPT_PROFILES[attempt]
    workload=profile.get('workload',workload);preflight=profile.get('preflight',preflight)
    spec=WORKLOAD_JOBS[workload]
    if live and client!='python' and not profile:raise ValueError('A live Spring task needs its explicit attempt profile')
    if profile and (not live or mode!=profile['mode'] or client!=profile['client']):
        raise ValueError('The attempt profile must match the authorized live client and mode')
    # All implementation and source snapshots are frozen before any provider call.
    producing=hashes();source_hash=sha(json.dumps(producing,sort_keys=True))
    out.mkdir(parents=True)
    java_build=build_java(out) if client=='spring-ai' else None
    snapshot(out,producing)
    kind='actual-provider' if live else 'fixture-provider'
    task_id=profile.get('task_id',client+'-'+mode)
    journal=BudgetJournal(BUDGET if live else out/'fixture-budget.sqlite3',kind=kind,
                          tasks=TASKS if live else [task_id])
    if profile:journal.authorize_tasks(profile.get('task_group',[task_id]),profile['additional_ceiling_usd'],profile['instruction'])
    transport=AnthropicTransport(load_key()) if live else None
    endpoint=None;thread=None;opened=False;outcome='harness-error';started=time.monotonic()
    try:
        with services(out/'services',workload) as running:
            token=request(BACKEND+'/_runs',{'require_execution':True},running.control)['task_token']
            initial=request(BACKEND+'/_state/'+token,control=running.control)
            save(out/'initial-repository.json',{'head':initial['head'],'tree_digest':initial['tree_digest']})
            spec.initial(out,initial)
            backend_tools=asyncio.run(definitions(token,mode,spec.task_options))
            tools=DEFINITION_ENCODERS[client](backend_tools);save(out/'tool-definitions.json',tools)
            root_lease=str(uuid.uuid4()) if mode=='ordinary' else None
            config={'kind':kind,'task_id':task_id,'client':client,'mode':mode,'source_sha256':producing,
                'task':spec.task,'system':spec.system,'workload':workload,'approval_policy':'withheld' if live else 'fixture',
                'task_fingerprint':hashlib.sha256(token.encode()).hexdigest(),'ordinary_execution_id':root_lease,
                'model_options':spec.model_options,'tool_definitions':tools,'require_execution':True,'attempt_profile':attempt,'token_preflight':preflight,
                'java_build':java_build,'backend_tool_definitions':backend_tools}
            save(out/'configuration.json',config)
            if not live:
                scenario=spec.scenario(token,mode,running.control,out)
                transport=FixtureTransport(scenario,fixture_reasoning)
            gateway=RecordingGateway(transport,journal,task_id,tools,out,options=spec.model_options,system=spec.system,preflight=preflight)
            local_key=secrets.token_hex(32)
            endpoint=Endpoint(gateway,local_key)
            thread=threading.Thread(target=endpoint.serve_forever,daemon=True);thread.start()
            job={'backend_url':BACKEND,'runtime_url':RUNTIME,'provider_url':'http://127.0.0.1:8894',
                'task_token':token,'task':spec.task,'mode':mode,'out':str(out),'model_options':spec.model_options,'task_options':spec.task_options,
                'gateway_key':local_key,'mcp_headers':{'x-execution-id':root_lease} if root_lease else {}}
            # This folder is ignored, and contains only temporary local credentials.
            private=out/'private';private.mkdir(mode=0o700);jobfile=private/'job.json';save(jobfile,job);jobfile.chmod(0o600)
            journal.open_task(task_id,source_hash);opened=True
            if root_lease:execution(token,root_lease,'open')
            client_started=time.monotonic()
            with (out/'client.log').open('w') as log:
                if java_build and class_hashes()!=java_build['class_sha256']:raise RuntimeError('Java classes changed after the clean build')
                process=subprocess.Popen(command(client,jobfile),cwd=ROOT,env=running.env,
                                         stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                try:code=process.wait(timeout=900)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL);process.wait();code=-9
            client_ms=(time.monotonic()-client_started)*1000
            # No child can submit another request. Finish any provider receipt first.
            with gateway.lock:pass
            # Prevent new generated programs, then settle every admitted operation.
            running.stop('runtime')
            runtime=lines(out/'services/runtime/execution-events.jsonl')
            save(out/'runtime-executions.json',runtime)
            known={r['execution_id'] for r in runtime if r['task_fingerprint']==config['task_fingerprint']}
            if root_lease:known.add(root_lease)
            for identity in known:execution(token,identity,'close')
            state=request(BACKEND+'/_state/'+token,control=running.control)
            # An open lease with no program receipt can only precede program dispatch.
            # Close it for safety; independent audit will reject an unexplained lease.
            for identity,status in state['state']['executions'].items():
                if status!='closed':execution(token,identity,'close')
            state=request(BACKEND+'/_state/'+token,control=running.control);save(out/'state.json',state)
            backend=out/'services/backend'/token
            calls=backend/'mcp-calls.jsonl'
            (out/'mcp-calls.jsonl').write_bytes(calls.read_bytes() if calls.exists() else b'')
            spec.collect(out,backend,state)
            outcome='client-finished' if code==0 else 'client-failed'
            count_ms=sum(x['elapsed_ms'] for name in ['token-counts.jsonl','preflight-failures.jsonl'] for x in lines(out/name))
            save(out/'execution.json',{'client_returncode':code,'client_elapsed_ms':client_ms,'token_preflight_elapsed_ms':count_ms,
                'client_elapsed_excluding_preflight_ms':client_ms-count_ms,
                'total_elapsed_ms':(time.monotonic()-started)*1000})
        assert hashes()==producing,'Sources changed during the run; preserve evidence and stop'
        if java_build:assert class_hashes()==java_build['class_sha256'],'Java classes changed during the run'
    finally:
        if endpoint:endpoint.shutdown();endpoint.server_close()
        if thread:thread.join(timeout=5)
        if opened:journal.close_task(task_id,outcome)
        save(out/'budget-journal.json',journal.export())
        if hasattr(transport,'close'):transport.close()
    report=audit(out)
    report.update(json.loads((out/'execution.json').read_text()))
    save(out/'result.json',report);print(json.dumps(report),flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=['ordinary','code'],required=True)
    parser.add_argument('--client',choices=['python','spring-ai'],default='python')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--live',action='store_true',help='Use the fixed two-task, USD 3.88 authorization')
    parser.add_argument('--attempt',choices=list(ATTEMPT_PROFILES),default='initial')
    parser.add_argument('--fixture-reasoning',action='store_true')
    parser.add_argument('--workload',choices=list(WORKLOAD_JOBS),default='coding')
    parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args();run(args.out,args.mode,live=args.live,client=args.client,attempt=args.attempt,
        fixture_reasoning=args.fixture_reasoning,workload=args.workload,preflight=args.preflight)
