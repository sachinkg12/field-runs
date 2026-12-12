import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from clients.adapters import SYSTEM
from live_budget import BudgetJournal, BudgetStop, LIVE_OPTIONS, RESERVATION, amount
from live_gateway import ProviderResponse, RecordingGateway
from live_audit import valid_verification,conversation


class FixtureProvider:
    kind='fixture-provider'
    def __init__(self,usage=None,status=200,stop='end_turn'):
        self.usage=usage or {'input_tokens':700,'output_tokens':300}
        self.status,self.stop,self.calls=status,stop,0
    def send(self,raw):
        self.calls+=1
        return ProviderResponse(self.status,json.dumps({'id':'msg_fixture','model':LIVE_OPTIONS['model'],
            'content':[{'type':'text','text':'done'}],'stop_reason':self.stop,'usage':self.usage}).encode(),'fixture-id')


class LiveBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.journal=BudgetJournal(self.folder/'budget.sqlite3',kind='fixture-provider',tasks=['a','b'])
        self.journal.open_task('a','sourcehash')
    def tearDown(self):self.temp.cleanup()

    def test_charge_and_restart_prevent_retry_reset_and_new_cap(self):
        request=self.journal.reserve('a','bodyhash')
        self.assertEqual(self.journal.settle(request,{'input_tokens':700,'output_tokens':300}),Decimal('.0044'))
        with self.assertRaises(BudgetStop):self.journal.settle(request,{'input_tokens':1,'output_tokens':1})
        self.journal.close_task('a','finished')
        restored=BudgetJournal(self.journal.path,kind='fixture-provider',tasks=['a','b'])
        with self.assertRaises(BudgetStop):restored.open_task('a','different-source')
        with self.assertRaises(BudgetStop):BudgetJournal(self.journal.path,kind='fixture-provider',tasks=['a','b','c'])
        with self.assertRaises(ValueError):BudgetJournal(self.journal.path,kind='fixture-provider',tasks=['a','b'],ceiling='4')
        restored.open_task('b','sourcehash')
        self.assertEqual(restored.export()['settled_usd'],'0.0044')

    def test_unknown_usage_stays_reserved_and_blocks_every_task(self):
        request=self.journal.reserve('a','hash')
        with self.assertRaises(BudgetStop):self.journal.settle(request,{'output_tokens':12})
        with self.assertRaises(BudgetStop):self.journal.reserve('a','next')
        self.journal.close_task('a','failed')
        with self.assertRaises(BudgetStop):self.journal.open_task('b','sourcehash')
        self.assertEqual(self.journal.export()['maximum_unsettled_usd'],str(RESERVATION))

    def test_explicit_replacement_preserves_original_authorization_costs_and_consumed_slots(self):
        request=self.journal.reserve('a','hash')
        self.journal.settle(request,{'input_tokens':700,'output_tokens':300})
        self.journal.close_task('a','failed')
        before=self.journal.export()
        self.journal.authorize_task('replacement','3.59','Explicit replacement instruction')
        restored=BudgetJournal(self.journal.path,kind='fixture-provider',tasks=['a','b'])
        after=restored.export()
        self.assertEqual(before['authorization'],after['authorization'])
        self.assertEqual(before['tasks'],after['tasks']);self.assertEqual(before['requests'],after['requests'])
        self.assertEqual(after['task_authorizations'][0]['baseline_usd'],'0.0044')
        restored.open_task('replacement','newsource');restored.close_task('replacement','finished')
        restored.authorize_task('replacement','3.59','Explicit replacement instruction')
        with self.assertRaises(BudgetStop):restored.open_task('replacement','another-source')
        with self.assertRaises(BudgetStop):restored.open_task('a','another-source')

    def test_replacement_cannot_increase_its_grant_or_ignore_unresolved_usage(self):
        with self.assertRaises(BudgetStop):self.journal.authorize_task('replacement','3.59','instruction')
        request=self.journal.reserve('a','hash');self.journal.close_task('a','unknown')
        with self.assertRaises(BudgetStop):self.journal.authorize_task('replacement','3.59','instruction')
        self.journal.settle(request,{'input_tokens':700,'output_tokens':300})
        with self.assertRaises(BudgetStop):self.journal.authorize_task('replacement','3.88','instruction')
        self.journal.authorize_task('replacement','3.59','instruction')
        with self.assertRaises(BudgetStop):self.journal.authorize_task('replacement','3.60','instruction')
        with self.assertRaises(BudgetStop):self.journal.authorize_task('replacement','3.59','different instruction')

    def test_replacement_reservation_obeys_tighter_incremental_limit(self):
        self.journal.close_task('a','finished')
        self.journal.authorize_task('replacement','2.09','instruction')
        self.journal.open_task('replacement','sourcehash')
        request=self.journal.reserve('replacement','hash')
        self.journal.settle(request,{'input_tokens':10_000,'output_tokens':100})
        # Global 3.88 ceiling has room, but the extra task's 2.09 ceiling does not.
        with self.assertRaises(BudgetStop):self.journal.reserve('replacement','next')

    def test_two_authorized_tasks_share_a_persistent_baseline_and_ceiling(self):
        self.journal.close_task('a','finished')
        self.journal.authorize_tasks(['spring-ordinary','spring-code'],'3.00','two tasks')
        self.journal.open_task('spring-ordinary','source')
        request=self.journal.reserve('spring-ordinary','hash')
        self.journal.settle(request,{'input_tokens':550_000,'output_tokens':0})
        self.journal.close_task('spring-ordinary','finished')
        restored=BudgetJournal(self.journal.path,kind='fixture-provider',tasks=['a','b'])
        restored.authorize_tasks(['spring-ordinary','spring-code'],'3.00','two tasks')
        self.assertEqual([g['baseline_usd'] for g in restored.export()['task_authorizations']],['0','0'])
        restored.open_task('spring-code','source')
        # 1.10 spent + 2.08192 reserve exceeds their shared 3.00, despite room under 3.88.
        with self.assertRaises(BudgetStop):restored.reserve('spring-code','hash')

    def test_group_authorization_cannot_partially_replace_a_previous_grant(self):
        self.journal.close_task('a','finished')
        self.journal.authorize_task('spring-ordinary','3.00','instruction')
        with self.assertRaises(BudgetStop):self.journal.authorize_tasks(['spring-ordinary','spring-code'],'3.00','instruction')
        self.assertEqual(len(self.journal.export()['task_authorizations']),1)

    def test_spring_history_cannot_omit_or_change_a_reasoning_signature(self):
        signed=[{'role':'assistant','content':[{'type':'thinking','thinking':'','signature':'opaque'},
            {'type':'tool_use','id':'one','name':'read_ticket','input':{}}]}]
        removed=deepcopy(signed);removed[0]['content'].pop(0)
        changed=deepcopy(signed);changed[0]['content'][0]['signature']='different'
        self.assertNotEqual(conversation(signed,'spring-ai'),conversation(removed,'spring-ai'))
        self.assertNotEqual(conversation(signed,'spring-ai'),conversation(changed,'spring-ai'))

    def test_concurrent_reservations_never_admit_two_requests(self):
        def reserve(_):
            try:return self.journal.reserve('a','hash')
            except BudgetStop:return None
        with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(reserve,range(8)))
        self.assertEqual(sum(x is not None for x in results),1)

    def test_worst_case_settlement_stops_next_request_before_cap(self):
        request=self.journal.reserve('a','hash')
        self.journal.settle(request,{'input_tokens':1_000_000,'output_tokens':8192})
        with self.assertRaises(BudgetStop):self.journal.reserve('a','next')
        self.assertLessEqual(Decimal(self.journal.export()['settled_usd']),Decimal('3.88'))

    def test_unapproved_pricing_and_bad_counts_are_not_treated_as_free(self):
        for usage in [None,{}, {'input_tokens':True,'output_tokens':3},
            {'input_tokens':1_000_001,'output_tokens':3}, {'input_tokens':1,'output_tokens':8193},
            {'input_tokens':1,'output_tokens':3,'speed':'fast'},
            {'input_tokens':1,'output_tokens':3,'server_tool_use':{'web_search_requests':1}},
            {'input_tokens':1,'output_tokens':3,'cache_read_input_tokens':1},
            {'input_tokens':1,'output_tokens':3,'new_billable_feature':1}]:
            with self.subTest(usage=usage),self.assertRaises(BudgetStop):amount(usage)

    def gateway(self,provider=None):
        return RecordingGateway(provider or FixtureProvider(),self.journal,'a',[],self.folder)
    def body(self):
        return {**deepcopy(LIVE_OPTIONS),'system':SYSTEM,'messages':[{'role':'user','content':'task'}],'tools':[]}

    def test_raw_receipts_equal_sent_and_received_bytes(self):
        provider=FixtureProvider();gateway=self.gateway(provider);body=json.dumps(self.body()).encode()
        status,response=gateway.reply(body);self.assertEqual(status,200)
        events=[json.loads(x) for x in (self.folder/'provider-events.jsonl').read_text().splitlines()]
        self.assertEqual(base64.b64decode(events[0]['request_base64']),body)
        self.assertEqual(base64.b64decode(events[1]['response_base64']),response)
        self.assertEqual(provider.calls,1);self.assertEqual(self.journal.export()['pending_reservations'],0)

    def test_reject_options_before_any_reservation_or_provider_call(self):
        provider=FixtureProvider();gateway=self.gateway(provider)
        for key,value in [('model','other'),('max_tokens',99999),('stream',True),('betas',['feature']),
                          ('tools',[{'name':'extra'}]),('system','other')]:
            body=self.body();body[key]=value
            with self.subTest(key=key),self.assertRaises((ValueError,KeyError)):gateway.reply(json.dumps(body).encode())
        self.assertEqual(provider.calls,0);self.assertEqual(self.journal.export()['requests'],[])

    def test_provider_failure_keeps_reservation_no_retry(self):
        for fail in ['transport','usage','status']:
            with self.subTest(fail=fail):
                with tempfile.TemporaryDirectory() as temp:
                    journal=BudgetJournal(Path(temp)/'budget.db',kind='fixture-provider',tasks=['a']);journal.open_task('a','hash')
                    provider=FixtureProvider(usage={'missing':1} if fail=='usage' else None,status=500 if fail=='status' else 200)
                    gateway=RecordingGateway(provider,journal,'a',[],Path(temp))
                    if fail=='transport':provider.send=lambda raw:(_ for _ in ()).throw(TimeoutError())
                    with self.assertRaises((BudgetStop,TimeoutError)):gateway.reply(json.dumps(self.body()).encode())
                    with self.assertRaises(BudgetStop):gateway.reply(json.dumps(self.body()).encode())
                    self.assertEqual(journal.export()['pending_reservations'],1)

    def test_truncated_output_is_charged_but_not_dispatched(self):
        gateway=self.gateway(FixtureProvider(stop='max_tokens'))
        status,body=gateway.reply(json.dumps(self.body()).encode())
        self.assertEqual(status,409);self.assertNotIn('content',json.loads(body))
        self.assertEqual(self.journal.export()['pending_reservations'],0)
        self.assertGreater(Decimal(self.journal.export()['settled_usd']),0)

    def test_standard_direct_caller_round_trips_but_server_callers_are_rejected(self):
        body=self.body();body['messages'].append({'role':'assistant','content':[
            {'type':'tool_use','id':'one','name':'read_ticket','input':{},'caller':{'type':'direct'}}]})
        gateway=self.gateway();gateway.validate(body)
        body['messages'][-1]['content'][0]['caller']={'type':'code_execution_20250825','tool_id':'server-tool'}
        with self.assertRaises(ValueError):gateway.validate(body)

    def test_provider_key_cannot_enter_child_environment(self):
        from transport import child_environment
        with patch.dict('os.environ',{'ANTHROPIC_API_KEY':'secret-a','OTHER_PROVIDER_KEY':'secret-b','OPENAI_API_KEY':'secret-c'}):
            env=child_environment()
        self.assertFalse(any('secret-' in value for value in env.values()))
        self.assertNotIn('OTHER_PROVIDER_KEY',env)

    def test_transport_disables_retries_redirects_and_environment_proxies(self):
        from live_gateway import AnthropicTransport
        with patch('httpx2.Client') as client:
            transport=AnthropicTransport('not-a-real-key')
            client.assert_called_once_with(timeout=180,follow_redirects=False,trust_env=False)
            transport.close()

    def test_malformed_candidate_output_is_an_auditable_failure(self):
        from app.verification import PythonVerifier,JavaVerifier
        from app.repository import MemoryRepository
        class Runner:
            def run(self,repository,image,command,stdin):
                return {'passed':True,'output':'debug output\n','diagnostics':''}
        results=[v.verify(MemoryRepository({})) for v in [PythonVerifier(Runner()),JavaVerifier(Runner())]]
        valid_verification({'results':results,'passed':False})
        self.assertTrue(all(not v['passed'] for v in results))

    def test_java_extra_output_cannot_keep_a_passing_aggregate(self):
        from app.verification import JavaVerifier,PythonVerifier
        from app.repository import MemoryRepository
        class Runner:
            def run(self,repository,image,command,stdin):
                expected=['value:','value:'+'|'.join('item-'+str(i) for i in range(5)),
                    'value:'+'|'.join('item-'+str(i) for i in range(13)),
                    'value:'+'|'.join('item-'+str(i) for i in range(13)),'error:IllegalStateException']
                return {'passed':True,'output':'\n'.join(expected+['debug']),'diagnostics':''}
        result=JavaVerifier(Runner()).verify(MemoryRepository({}))
        self.assertFalse(result['passed']);self.assertFalse(any(c['passed'] for c in result['checks']))


if __name__=='__main__':unittest.main()
