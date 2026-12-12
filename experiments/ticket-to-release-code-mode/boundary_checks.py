from pathlib import Path
import json,os,secrets,signal,subprocess,sys,threading,time,shutil,urllib.error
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
     server=Supervisor(out/'runtime',30)
     thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
     token=request(BACKEND+'/_runs',{'require_execution':True},control)['task_token']
     # Establish a normal call before probing termination. No model is involved.
     warm=request('http://127.0.0.1:8893/execute',{'task_token':token,'code':'async()=>await release.read_ticket({})'})
     assert warm['result']['ok']
     server.deadline=1
     # Hold startup, using only a test-side barrier, so recovery cannot finish
     # between the health request and the admission request being checked.
     allow_recovery=threading.Event()
     start_worker=server.worker.start
     def held_start(cancel=None):
      while not allow_recovery.wait(.01):
       if cancel is not None and cancel.is_set():raise RuntimeError('Test startup cancelled')
      return start_worker(cancel=cancel)
     server.worker.start=held_start
     old_process=server.worker.process
     old_instance=server.worker.instance
     started=time.monotonic()
     value=request('http://127.0.0.1:8893/execute',{'task_token':token,'code':'async()=>{while(true){}}'})
     elapsed=time.monotonic()-started
     assert value.get('watchdog_stopped') is True and elapsed<15,(value,elapsed)
     assert value['execution_closed'] and value['worker_recovering']
     assert old_process.poll() is not None,'Timed-out worker process is still running'
     state=request(BACKEND+'/_state/'+token,control=control)
     assert state['state']['executions'][value['execution_id']]=='closed'
     results['busy_loop_stopped']={'passed':True,'configured_seconds':1,'response_limit_seconds':15,'observed_seconds':elapsed,'response':value,'old_worker_exited':True}
     # Recovery has its own existing 60-second startup bound. It is not part of
     # termination or settlement, and must not falsely advertise readiness.
     try:
      health=request('http://127.0.0.1:8893/health',timeout=1)
     except urllib.error.HTTPError as error:
      assert error.code==503
      health=json.load(error)
      assert not health['ready'] and health['recovering']
      try:
       request('http://127.0.0.1:8893/execute',{'task_token':token,'code':'async()=>1'},timeout=1)
      except urllib.error.HTTPError as rejected:
       assert rejected.code==503 and json.load(rejected)['retryable']
      else:raise AssertionError('Execution admitted during recovery')
     else:raise AssertionError('Health advertised readiness during held recovery')
     after=request(BACKEND+'/_state/'+token,control=control)
     assert after['events']==state['events'],'Rejected recovery request reached the backend'
     results['unavailable_during_recovery']={'passed':True,'test_startup_barrier':True,
         'health_status':503,'execution_status':503,'no_new_backend_events':True}
     allow_recovery.set()
     deadline=time.monotonic()+60
     while not server.ready:
      if server.broken or time.monotonic()>deadline:raise RuntimeError('Worker did not recover')
      time.sleep(.05)
     server.deadline=30
     normal=request('http://127.0.0.1:8893/execute',{'task_token':token,'code':'async()=>await release.read_ticket({})'})
     assert normal['result']['ok']
     assert server.worker.instance!=old_instance
     results['worker_recovered']={'passed':True,'response':normal,'new_worker_instance':True}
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
