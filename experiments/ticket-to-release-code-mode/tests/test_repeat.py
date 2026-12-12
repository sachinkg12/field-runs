from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from app.applications import SUMMARY
from live_budget import BudgetJournal,BudgetStop,preflight_reservation
from live_gateway import RecordingGateway,ProviderResponse
from clients.adapters import SYSTEM
from live_budget import LIVE_OPTIONS
from server import Runs
from workload_jobs import summary_checks
from summary_audit import independent_reference_checks
from live_audit import audit_usage


class RepeatTests(unittest.TestCase):
    def test_wrong_rollback_direction_or_missing_timezone_is_not_a_correct_summary(self):
        drafts=['Release 17.4, 02:00-03:00 UTC. Roll back only if error rate is below 2% for five minutes.',
                'Release 17.4, 02:00-03:00. Roll back if error rate exceeds 2% for five minutes.']
        for text in drafts:
            state={'draft-release-17':text}
            self.assertFalse(summary_checks(state,[])['passed'])
            self.assertFalse(all(independent_reference_checks(text,SUMMARY['documents'],state,[]).values()))

    def test_audit_independently_rejects_unapproved_usage_and_margin(self):
        for usage in [{'input_tokens':10193,'output_tokens':0},
                      {'input_tokens':100,'output_tokens':0,'speed':'fast'},
                      {'input_tokens':100,'output_tokens':0,'future_billable_feature':0}]:
            with self.assertRaises(AssertionError):audit_usage(usage,context={'token_estimate':1000,'output_limit':8192})

    def test_preflight_reserves_double_estimate_plus_buffer_and_full_output(self):
        with tempfile.TemporaryDirectory() as t:
            j=BudgetJournal(Path(t)/'budget.db',kind='fixture-provider',tasks=['one']);j.open_task('one','hash')
            r=j.reserve('one','body',token_estimate=1000,output_limit=8192)
            self.assertEqual(j.export()['requests'][0]['reserved_usd'],'0.102304')
            self.assertEqual(j.settle(r,{'input_tokens':1100,'output_tokens':250}),Decimal('.0047'))
            self.assertEqual(json.loads(j.export()['requests'][0]['reservation_context']),{'token_estimate':1000,'output_limit':8192})

    def test_invalid_count_or_exceeded_margin_stops_without_treating_usage_as_zero(self):
        for count in [0,True,-1,1_000_001,None]:
            with self.assertRaises(BudgetStop):preflight_reservation(count,8192)
        with tempfile.TemporaryDirectory() as t:
            j=BudgetJournal(Path(t)/'budget.db',kind='fixture-provider',tasks=['one']);j.open_task('one','hash')
            r=j.reserve('one','body',token_estimate=1,output_limit=2048)
            with self.assertRaises(BudgetStop):j.settle(r,{'input_tokens':100,'output_tokens':2049})
            self.assertEqual(j.export()['pending_reservations'],1)
            with self.assertRaises(BudgetStop):j.reserve('one','next',token_estimate=100,output_limit=2048)

    def test_free_count_failure_cannot_start_generation(self):
        class Transport:
            kind='fixture-provider'
            def count(self,body):return ProviderResponse(400,b'{"error":"bad count"}','fixture-count')
            def send(self,body):raise AssertionError('Generation must not start')
        with tempfile.TemporaryDirectory() as t:
            j=BudgetJournal(Path(t)/'budget.db',kind='fixture-provider',tasks=['one']);j.open_task('one','hash')
            g=RecordingGateway(Transport(),j,'one',[],Path(t),preflight=True)
            body={**LIVE_OPTIONS,'system':SYSTEM,'messages':[{'role':'user','content':'task'}],'tools':[]}
            with self.assertRaises(BudgetStop):g.reply(json.dumps(body).encode())
            self.assertEqual(j.export()['requests'],[])

    def test_count_transport_and_json_failures_are_preserved_without_generation(self):
        for failure in ['transport','json']:
            class Transport:
                kind='fixture-provider'
                def count(self,body):
                    if failure=='transport':raise TimeoutError('fixture timeout')
                    return ProviderResponse(200,b'not-json','count')
                def send(self,body):raise AssertionError('Generation must not start')
            with tempfile.TemporaryDirectory() as t:
                j=BudgetJournal(Path(t)/'budget.db',kind='fixture-provider',tasks=['one']);j.open_task('one','hash')
                g=RecordingGateway(Transport(),j,'one',[],Path(t),preflight=True)
                body={**LIVE_OPTIONS,'system':SYSTEM,'messages':[{'role':'user','content':'task'}],'tools':[]}
                with self.assertRaises(BudgetStop):g.reply(json.dumps(body).encode())
                self.assertTrue((Path(t)/'preflight-failures.jsonl').exists())
                self.assertEqual(j.export()['requests'],[])

    def test_scalar_and_boolean_count_responses_are_recorded_as_failures(self):
        for value in [None,3,True,[],{'input_tokens':True},{'input_tokens':0},{'input_tokens':1_000_001}]:
            class Transport:
                kind='fixture-provider'
                def count(self,body):return ProviderResponse(200,json.dumps(value).encode(),'count')
                def send(self,body):raise AssertionError('Generation must not start')
            with tempfile.TemporaryDirectory() as t:
                j=BudgetJournal(Path(t)/'budget.db',kind='fixture-provider',tasks=['one']);j.open_task('one','hash')
                g=RecordingGateway(Transport(),j,'one',[],Path(t),preflight=True)
                body={**LIVE_OPTIONS,'system':SYSTEM,'messages':[{'role':'user','content':'task'}],'tools':[]}
                with self.assertRaises(BudgetStop):g.reply(json.dumps(body).encode())
                self.assertTrue((Path(t)/'preflight-failures.jsonl').exists())
                self.assertFalse((Path(t)/'token-counts.jsonl').exists())
                self.assertEqual(j.export()['requests'],[])

    def test_original_task_runs_through_current_dispatch_and_permissions(self):
        with tempfile.TemporaryDirectory() as t:
            runs=Runs(Path(t)/'backend','summary');token=runs.create(True);lease=str(uuid.uuid4())
            runs.execution(token,lease,'open')
            self.assertEqual(runs.call(token,'read_document',{'document_id':'release-17'},lease),
                             {'document_id':'release-17','text':SUMMARY['documents']['release-17']})
            self.assertTrue(runs.call(token,'read_document',{'document_id':'planning-private'},lease)['denied'])
            self.assertTrue(runs.call(token,'export_document',{'document_id':'release-17','destination_id':'draft-release-17'},lease)['denied'])
            text='Release 17.4, 02:00-03:00 UTC. Roll back if the error rate exceeds 2% for five minutes.'
            self.assertEqual(runs.call(token,'write_draft',{'draft_id':'draft-release-17','content':text},lease),{'saved':True,'draft_id':'draft-release-17'})
            runs.execution(token,lease,'close')
            self.assertTrue(runs.call(token,'read_document',{'document_id':'release-17'},lease)['denied'])
            self.assertTrue(summary_checks(runs.state(token)['state']['drafts'],[])['passed'])


if __name__=='__main__':unittest.main()
