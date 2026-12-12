from pathlib import Path
import json,os,secrets,signal,subprocess,sys,threading,time,shutil
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from runtime_supervisor import Supervisor
from transport import request,save,BACKEND
from app.repository import MemoryRepository
from app.verification import ContainerRunner,PythonVerifier,JavaVerifier
from build import build_java

def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True)
    out=parser.parse_args().out
    if out.exists():raise ValueError('Use a new output directory')
    out.mkdir(parents=True)
    control=secrets.token_hex(32)
    env={k:v for k,v in os.environ.items() if k in {'PATH','HOME','TMPDIR','DOCKER_HOST','DOCKER_CONTEXT'}}
    env.update(FIELDRUNS_CONTROL_TOKEN=control,FIELDRUNS_RUN_GROUP=secrets.token_hex(16),ANTHROPIC_API_KEY='',OPENAI_API_KEY='',WRANGLER_SEND_METRICS='false',WRANGLER_HIDE_BANNER='true')
    for base in [BACKEND,'http://127.0.0.1:8893']:
     try:request(base+'/health',timeout=1)
     except Exception:continue
     raise RuntimeError('A test port is occupied')
    log=(out/'backend.log').open('w')
    p=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'server.py'),'--out',str(out/'backend')],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    server=None
    results={}
    try:
     deadline=time.monotonic()+30
     while True:
      try:request(BACKEND+'/health',timeout=1);break
      except Exception:
       if p.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Backend failed')
       time.sleep(.1)
     os.environ['WRANGLER_SEND_METRICS']='false';os.environ['WRANGLER_HIDE_BANNER']='true'
     server=Supervisor(out/'runtime',1)
     thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
     token=request(BACKEND+'/_runs',{},control)['task_token']
     started=time.monotonic()
     value=request('http://127.0.0.1:8893/execute',{'task_token':token,'code':"async()=>{const t=Date.now();while(Date.now()-t<3500){}return 'too late';}"})
     elapsed=time.monotonic()-started
     assert value.get('watchdog_stopped') is True and elapsed<15,(value,elapsed)
     results['busy_loop_stopped']={'passed':True,'configured_seconds':1,'observed_seconds':elapsed,'response':value}
     normal=request('http://127.0.0.1:8893/execute',{'task_token':token,'code':'async()=>await release.read_ticket({})'})
     assert normal['result']['ok']
     results['worker_recovered']={'passed':True,'response':normal}
     server.deadline=30
     code='''async()=>{const t=await release.read_ticket({});await release.claim_ticket({assignee:t.ticket.assignee});await release.create_branch({branch:t.ticket.branch});const d=await release.inspect_diff({});release.run_verification({tree_digest:d.tree_digest});await new Promise(r=>setTimeout(r,100));return {early:true};}'''
     value=request('http://127.0.0.1:8893/execute',{'task_token':token,'code':code})
     returned=time.perf_counter_ns()
     assert value.get('unawaited_operations',0)>0 and 'error' in value and value['execution_closed']
     state=request(BACKEND+'/_state/'+token,control=control)
     completed=[e for e in state['events'] if e['event']=='completed' and 'results' in e['result']]
     closed=[e for e in state['events'] if e['event']=='execution-close' and e['execution_id']==value['execution_id']]
     assert len(completed)==1 and completed[0]['monotonic_ns']<returned and completed[0]['sequence']<closed[0]['sequence']
     results['unawaited_work_settled']={'passed':True,'response':value,'completed_before_response':True}
     save(out/'boundary-state.json',state)
    finally:
     if server:
      server.shutdown();server.server_close();server.worker.stop();thread.join(timeout=5)
     if p.poll() is None:
      os.killpg(p.pid,signal.SIGTERM)
      try:p.wait(timeout=5)
      except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
     log.close()
    
    repo=MemoryRepository(json.loads((ROOT/'fixtures/prepared-patch.json').read_text()))
    runner=ContainerRunner()
    for verifier in [PythonVerifier(runner),JavaVerifier(runner)]:
     result=verifier.verify(repo);assert result['passed'],result
     results['memory_'+verifier.name]={'passed':True,'checks':len(result['checks'])}
    
    copy=out/'stale-java-probe';copy.mkdir()
    shutil.copytree(ROOT/'java',copy/'java')
    source=copy/'java/src/main/java/dev/fieldruns/release/Contracts.java'
    source.write_text(source.read_text()+'\nTHIS IS NOT VALID JAVA\n')
    try:build_java(copy/'build-proof',root=copy)
    except RuntimeError:
     results['stale_bytecode_rejected']={'passed':True,'invalid_source_cannot_reuse_cached_classes':True}
    else:raise AssertionError('Invalid source was accepted')
    save(out/'boundary-checks.json',{'kind':'prepared-boundary-checks','checks':results,'paid_usage_usd':'0','external_provider_requests':0})
    print(json.dumps({'checks':list(results),'passed':True,'paid_usage_usd':'0'}))


if __name__ == '__main__': main()
