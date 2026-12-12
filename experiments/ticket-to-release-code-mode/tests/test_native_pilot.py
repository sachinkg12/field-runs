import asyncio
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from clients.contracts import Definition
from clients.runner import AgentRunner
from credential_smoke import CATALOG,AUTHORIZATION
from native_models import NativeModel,CODECS
from native_audit import validate_task,sha,gemini_id,required_id
from native_budget import NativeBudget,NativeTransport,charge,usage_for,MAX_REQUESTS,LiveNativeBudget,BASELINE,reservation_input_rate,REPLACEMENT_GRANTS
from native_pilot import FixtureSender,SmokeScenario,SmokeStrategy


class NativeAdapters(unittest.TestCase):
    def test_all_three_native_tool_round_trips_keep_opaque_history(self):
        for name,p in CATALOG.items():
            with self.subTest(provider=name),tempfile.TemporaryDirectory() as d:
                b=NativeBudget(Path(d)/'budget.json');task='tool-smoke:'+p.model;b.open_task(task,p,'hash','tool-smoke')
                bodies=[];sender=FixtureSender(p,SmokeScenario())
                def send(body):bodies.append(json.loads(json.dumps(body)));return sender(body)
                t=NativeTransport(p,'',b,task,Path(d)/'requests',send)
                result=asyncio.run(AgentRunner(NativeModel(p,'system',512,t),SmokeStrategy()).run('probe'))
                self.assertEqual(result['final'],'FIELD-RUNS-7319');self.assertEqual(len(bodies),2)
                first=json.loads((Path(d)/'requests/001/response.json').read_text())
                codec=CODECS[name]();replayed=codec.assistant(first)
                second=bodies[1].get('messages',bodies[1].get('input'))
                self.assertEqual(second[1:1+len(replayed)],replayed)
                self.assertIn('FIELD-RUNS-7319',json.dumps(second[-1]))
                self.assertEqual(b.summary()['held_usd'],'0')

    def test_gemini_stateless_id_absence_preserves_local_receipt_identity(self):
        r={'object':'interaction','created':'2026-12-11T16:47:37Z','updated':'2026-12-11T16:47:37Z',
            'steps':[{'type':'thought','signature':'native-opaque'}]}
        self.assertEqual(gemini_id(r,{'response_sha256':'hash'},{'store':False}),'local-response-sha256:hash')
        with self.assertRaises(AssertionError):gemini_id(r,{'response_sha256':'hash'},{'store':True})
        r['steps'][0]['signature']='fixture-opaque'
        with self.assertRaises(AssertionError):gemini_id(r,{'response_sha256':'hash'},{'store':False})
        with self.assertRaises(AssertionError):required_id({}, {}, {})

    def test_fixture_evidence_cannot_be_relabelled_as_live(self):
        p=CATALOG['openai'];source={'test.py':'hash'}
        config={'task_id':'workflow:'+p.model+':summary:ordinary','provider':'openai','kind':'actual-provider',
            'workload':'summary','mode':'ordinary','source_sha256':source}
        task={'id':config['task_id'],'model':p.model,'kind':'workflow','evidence_kind':'fixture-provider',
            'source_sha256':sha(json.dumps(source,sort_keys=True).encode()),'status':'finished'}
        with self.assertRaises(AssertionError):validate_task(config,{'native_tasks':[task]})
        config['kind']='fixture-provider';validate_task(config,{'native_tasks':[task]})
        task['source_sha256']='different'
        with self.assertRaises(AssertionError):validate_task(config,{'native_tasks':[task]})

    def test_consumed_attempt_and_unresolved_request_survive_restart(self):
        p=CATALOG['openai'];task='tool-smoke:'+p.model
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'b.json';b=NativeBudget(path);b.open_task(task,p,'hash','tool-smoke')
            ident,_=b.reserve_native(task,p,{},512)
            again=NativeBudget(path)
            with self.assertRaises(ValueError):again.reserve_native(task,p,{},512)
            again.settle(ident,Decimal('.001'),{})
            again.close_task(task,'failed')
            with self.assertRaises(ValueError):again.open_task(task,p,'hash','tool-smoke')
            with self.assertRaises(ValueError):again.open_task('invented',p,'hash','workflow')
            self.assertEqual(again.export()['authorization'],AUTHORIZATION)

    def test_global_cap_holds_across_providers_and_task_closure(self):
        p=CATALOG['claude'];task='tool-smoke:'+p.model
        with tempfile.TemporaryDirectory() as d:
            b=NativeBudget(Path(d)/'b.json');b.open_task(task,p,'h','tool-smoke')
            with b.transaction() as data:
                data['requests'].append({'id':'earlier','settled_usd':'4.9','reserved_usd':'.1','kind':'credential-smoke'})
            with self.assertRaises(ValueError):b.reserve_native(task,p,{},512)
            self.assertEqual(b.summary()['available_usd'],'0.1')

    def test_live_budget_cannot_initialize_or_lose_earlier_charges(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'existing.json'
            with self.assertRaises(ValueError):LiveNativeBudget(path)
            self.assertFalse(path.exists())
            path.write_text('')
            with self.assertRaises(ValueError):LiveNativeBudget(path)
            path.write_text(json.dumps({'authorization':AUTHORIZATION,'requests':[]}))
            with self.assertRaises(ValueError):LiveNativeBudget(path)
            rows=[{'id':i,'settled_usd':c,'kind':'credential-smoke','reserved_usd':'.03'} for i,c in BASELINE.items()]
            path.write_text(json.dumps({'authorization':AUTHORIZATION,'requests':rows}))
            b=LiveNativeBudget(path)
            self.assertEqual(b.summary()['available_usd'],'4.9997785')
            self.assertEqual(len(b.export()['requests']),4)

    def test_openai_actual_cache_write_receipt_and_worst_price_reservation(self):
        p=CATALOG['openai']
        r={'service_tier':'default','usage':{'input_tokens':1129,'output_tokens':65,'total_tokens':1194,
            'input_tokens_details':{'cached_tokens':0,'cache_write_tokens':1073,
                'cache_write_tokens_details':{'ttl_12h_tokens':0,'ttl_30m_tokens':1073}}}}
        self.assertEqual(charge(p,usage_for(p,r),8192),Decimal('.0034445'))
        self.assertEqual(reservation_input_rate(p),Decimal('5'))
        r['usage']['input_tokens_details']['cache_write_tokens_details']['ttl_12h_tokens']=1
        with self.assertRaises(ValueError):usage_for(p,r)

    def test_replacement_is_one_use_and_preserves_original_and_ceiling(self):
        p=CATALOG['openai'];identity=next(iter(REPLACEMENT_GRANTS));original=REPLACEMENT_GRANTS[identity]['original']
        with tempfile.TemporaryDirectory() as d:
            b=NativeBudget(Path(d)/'journal.json')
            b.open_task(original,p,'old-source','workflow','actual-provider');b.close_task(original,'failed')
            b.open_task(identity,p,'new-source','workflow','actual-provider');b.close_task(identity,'finished')
            self.assertEqual(b.summary()['pilot_cap_usd'],'5')
            self.assertEqual(len(b.export()['native_tasks']),2)
            with self.assertRaises(ValueError):b.open_task(identity,p,'new-source','workflow','actual-provider')
            with self.assertRaises(ValueError):b.open_task(identity.replace('replacement-1','replacement-2'),p,'s','workflow','actual-provider')

    def test_native_usage_and_cache_accounting(self):
        p=CATALOG['gemini'];r={'usage':{'total_input_tokens':100,'total_output_tokens':10,'total_thought_tokens':20,'total_tokens':130,'total_cached_tokens':20,'total_tool_use_tokens':40}}
        u=usage_for(p,r);self.assertEqual(charge(p,u,512),Decimal('.0003465'))
        r['usage']['total_tokens']=170
        with self.assertRaises(ValueError):usage_for(p,r)
        with self.assertRaises(ValueError):charge(p,{'input':200001,'output':1,'cached':0},512)

    def test_http_failure_is_recorded_and_not_retried(self):
        p=CATALOG['claude'];task='tool-smoke:'+p.model
        with tempfile.TemporaryDirectory() as d:
            b=NativeBudget(Path(d)/'b.json');b.open_task(task,p,'h','tool-smoke');count=[]
            def fail(body):count.append(1);return 429,{'error':'unavailable'},'req-id'
            t=NativeTransport(p,'',b,task,Path(d)/'r',fail)
            with self.assertRaises(RuntimeError):t.send({},512)
            with self.assertRaises(ValueError):t.send({},512)
            self.assertEqual(len(count),1);self.assertNotEqual(b.summary()['held_usd'],'0')
            self.assertEqual(json.loads((Path(d)/'r/001/receipt.json').read_text())['status'],429)

    def test_echoed_secret_is_redacted_including_request_id(self):
        p=CATALOG['claude'];task='tool-smoke:'+p.model;secret='fake-key-12345'
        with tempfile.TemporaryDirectory() as d:
            b=NativeBudget(Path(d)/'b.json');b.open_task(task,p,'h','tool-smoke')
            def echo(body):return 200,{'model':p.model,'usage':{'input_tokens':1,'output_tokens':1},'content':[{'type':'text','text':secret}]},secret
            t=NativeTransport(p,secret,b,task,Path(d)/'r',echo);result=t.send({},512)
            self.assertNotIn(secret,json.dumps(result))
            for f in Path(d).rglob('*'):
                if f.is_file():self.assertNotIn(secret,f.read_text())

    def test_truncation_does_not_look_like_a_successful_answer(self):
        for name,response in [('claude',{'stop_reason':'max_tokens'}),('openai',{'status':'incomplete'}),('gemini',{'status':'incomplete'})]:
            with self.assertRaises(ValueError):CODECS[name]().normalize(response)

    def test_conversation_cannot_be_rewritten_between_tool_turns(self):
        p=CATALOG['gemini']
        class Transport:
            def send(self,body,limit):return FixtureSender(p,SmokeScenario())(body)[1]
        model=NativeModel(p,'system',512,Transport());tools=asyncio.run(SmokeStrategy().definitions())
        blocks=asyncio.run(model.next([{'role':'user','content':'probe'}],tools))
        with self.assertRaises(ValueError):asyncio.run(model.next([{'role':'user','content':'other'},{'role':'assistant','content':blocks},{'role':'user','content':[]}],tools))


if __name__=='__main__':unittest.main()
