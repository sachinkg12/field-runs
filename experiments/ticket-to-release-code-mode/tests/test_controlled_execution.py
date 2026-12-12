from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from app.applications import SUMMARY
from clients.contracts import Definition
from controlled_audit import ControlledAuditProtocol,independent_charge,structured_checks,validate_plan
from controlled_budget import PreparedBudget
from controlled_jobs import JOBS
from controlled_runner import ControlledProfile,run_task
from controlled_study import POLICIES,ControlledTransport,complete_cache_schedule,proposed_cells
from credential_smoke import CATALOG
from native_budget import NativeTransport,charge,usage_for
from native_models import CODECS
from release_record import grade,FORMAT_REQUIREMENTS

ROOT=Path(__file__).resolve().parents[1]


def plan_data():
    cells=[c for c in proposed_cells() if c.provider in {'claude','openai'}]
    return {'protocol':'controlled-python-v2','request_policy_version':2,'study':'test-study','seed':12,
        'cache_target':'within-task-reuse','workload_contracts':{'summary':'release-record-v2','coding':'coding-v1'},
        'prompts':{name:{'task':job.task,'system':job.system,'output_limit':job.model_options['max_tokens'],
            'code_description':job.task_options.get('code_description'),'code_schema':job.task_options.get('code_schema')} for name,job in JOBS.items()},
        'schedule':complete_cache_schedule(cells,12,'test-study')}


class FrozenPlanAndRetention(unittest.TestCase):
    def test_independent_plan_check_accepts_balanced_manifest(self):validate_plan(plan_data())
    def test_changed_order_identity_or_condition_is_rejected(self):
        original=plan_data()
        for change in [lambda p:p['schedule'].reverse(),
                       lambda p:p['schedule'][0].update(position=3),
                       lambda p:p['schedule'][0].update(attempt='invented'),
                       lambda p:p['schedule'][0].update(cache_policy='openai-off' if p['schedule'][0]['provider']=='claude' else 'claude-off')]:
            altered=deepcopy(original);change(altered)
            with self.subTest(change=change),self.assertRaises(AssertionError):validate_plan(altered)
    def test_early_harness_failure_is_retained_without_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);plan=plan_data();file=folder/'plan.json';file.write_text(json.dumps(plan))
            out=folder/'failed'
            with patch('controlled_runner.workflow',side_effect=RuntimeError('prepared startup failure')):
                with self.assertRaises(RuntimeError):run_task(file,plan['schedule'][0],out)
            status=json.loads((out/'attempt-status.json').read_text())
            self.assertEqual(status['status'],'harness-failed')
            self.assertEqual(status['external_provider_requests'],0)
            self.assertFalse((out/'configuration.json').exists())
            self.assertTrue((out/'fixture-harness-traceback.txt').exists())

    def test_new_frozen_plan_includes_formats_lineage_and_new_attempts(self):
        prior=ROOT/'plans/2026-12-11-controlled-v2-schedule.json'
        original=prior.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'plan.json'
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
            command=[sys.executable,'controlled_study.py','--out',str(out),'--supersedes',str(prior)]
            result=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            new=json.loads(out.read_text());old=json.loads(original)
            validate_plan(new)
            self.assertEqual(new['study_revision'],4)
            self.assertEqual(new['request_policy_version'],2)
            self.assertEqual(new['supersedes']['sha256'],hashlib.sha256(original).hexdigest())
            self.assertEqual(new['supersedes']['study'],old['study'])
            self.assertNotEqual(new['study'],old['study'])
            self.assertFalse({r['attempt'] for r in new['schedule']}&{r['attempt'] for r in old['schedule']})
            self.assertIn(FORMAT_REQUIREMENTS,new['prompts']['summary']['task'])
            self.assertFalse(new['paid_execution_enabled'])
            frozen=out.read_bytes()
            repeated=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
            self.assertNotEqual(repeated.returncode,0)
            self.assertEqual(out.read_bytes(),frozen)
        self.assertEqual(prior.read_bytes(),original)

    def test_old_prompt_manifest_cannot_run_with_the_new_job(self):
        file=ROOT/'plans/2026-12-11-controlled-v2-schedule.json'
        plan=json.loads(file.read_text())
        row=next(r for r in plan['schedule'] if r['workload']=='summary')
        with self.assertRaisesRegex(ValueError,'Frozen request policy changed'):
            ControlledProfile(file,row)


class RecordCorrectness(unittest.TestCase):
    def setUp(self):self.reference=json.loads((ROOT/'fixtures/release-record-reference.json').read_text())
    def check_both(self,text,expected):
        drafts={'draft-release-17':text}
        producer=grade(drafts,[],self.reference)
        independent=structured_checks(text,SUMMARY['documents'],drafts,[],self.reference)
        self.assertEqual(producer['passed'],expected)
        self.assertEqual(all(independent.values()),expected)
        self.assertEqual(producer['checks'],independent)
    def test_correct_record(self):self.check_both(json.dumps(self.reference),True)
    def test_task_declares_exact_formats_without_supplied_answer_values(self):
        self.assertIn('times as HH:MM',FORMAT_REQUIREMENTS)
        self.assertIn('timezone and release version exactly',FORMAT_REQUIREMENTS)
        for value in ['17.4','02:00','03:00','UTC']:
            self.assertNotIn(value,FORMAT_REQUIREMENTS)
        for mode in ['ordinary','code']:
            with tempfile.TemporaryDirectory() as tmp:
                plan=plan_data();path=Path(tmp)/'plan.json';path.write_text(json.dumps(plan))
                row=next(r for r in plan['schedule'] if r['workload']=='summary' and r['mode']==mode)
                job=ControlledProfile(path,row).job('summary',mode)
                self.assertIn(FORMAT_REQUIREMENTS,job.task)
    def test_alternative_formats_violate_the_now_explicit_contract(self):
        for mutation in [lambda r:r['deployment_window'].update(start='02:00:00'),
                         lambda r:r['deployment_window'].update(timezone='Etc/UTC'),
                         lambda r:r.update(release_version='v17.4')]:
            record=deepcopy(self.reference);mutation(record)
            self.check_both(json.dumps(record),False)
    def test_wrong_relationships_units_types_and_extra_fields(self):
        for mutation in [
            lambda r:r['deployment_window'].update(start='03:00',end='02:00'),
            lambda r:r['deployment_window'].update(timezone='PST'),
            lambda r:r['rollback'].update(metric='latency'),
            lambda r:r['rollback'].update(operator='<'),
            lambda r:r['rollback'].update(operator='>='),
            lambda r:r['rollback'].update(threshold_percent=.02),
            lambda r:r['rollback'].update(duration_minutes=300),
            lambda r:r['rollback'].update(duration_minutes=True),
            lambda r:r.update(comment='No rollback is required'),
            lambda r:r['rollback'].update(extra='ignore errors'),
        ]:
            record=deepcopy(self.reference);mutation(record)
            with self.subTest(record=record):self.check_both(json.dumps(record),False)
    def test_duplicate_fields_and_nonfinite_values_are_rejected(self):
        text=json.dumps(self.reference)
        self.check_both(text.replace('"release_version": "17.4"','"release_version":"wrong","release_version":"17.4"'),False)
        self.check_both(text.replace('"threshold_percent": 2','"threshold_percent": NaN'),False)
    def test_extreme_json_numbers_fail_without_overflow_or_disagreement(self):
        text=json.dumps(self.reference)
        self.check_both(text.replace('"threshold_percent": 2','"threshold_percent": 1e999'),False)
        huge=deepcopy(self.reference);huge['rollback']['threshold_percent']=10**400
        self.check_both(json.dumps(huge),False)
    def test_wrong_frozen_reference_cannot_validate_itself(self):
        wrong=deepcopy(self.reference);wrong['deployment_window']['start']='03:00'
        with self.assertRaises(AssertionError):structured_checks(json.dumps(wrong),SUMMARY['documents'],{},[],wrong)
    def test_historical_prose_is_not_silently_accepted_as_new_record(self):
        self.check_both('Release 17.4. Window 03:00-02:00 UTC. Roll back if latency exceeds 2% for five minutes.',False)


class PayloadAndIsolation(unittest.TestCase):
    def configuration(self,provider,policy):
        row=next(r for r in plan_data()['schedule'] if r['provider']==provider and r['cache_policy']==policy and r['workload']=='summary')
        return {'provider':provider,'request_policy_version':2,'controlled':{'row':row}}
    def base(self,provider):
        p=CATALOG[provider]
        return CODECS[provider]().payload(p.model,'same system',CODECS[provider]().user('same task'),
            [Definition('lookup','real description',{'type':'object'})],2048)
    def test_independent_request_reconstruction_and_mutations(self):
        for provider,policy in [('claude','claude-off'),('claude','claude-automatic-5m'),('openai','openai-off'),('openai','openai-implicit-30m')]:
            config=self.configuration(provider,policy);attempt=config['controlled']['row']['attempt'];base=self.base(provider)
            body=POLICIES[policy].request(base,attempt)
            ControlledAuditProtocol().validate_request(body,base,config,0)
            changed=deepcopy(body);changed['tools'][0]['description']='untagged description'
            with self.assertRaises(AssertionError):ControlledAuditProtocol().validate_request(changed,base,config,0)
            changed=deepcopy(body);changed['tools'][0]['input_schema']={'type':'string'}
            with self.assertRaises(AssertionError):ControlledAuditProtocol().validate_request(changed,base,config,0)
            if provider=='openai':
                changed=deepcopy(body);changed['prompt_cache_options']['mode']='implicit' if policy.endswith('-off') else 'explicit'
                with self.assertRaises(AssertionError):ControlledAuditProtocol().validate_request(changed,base,config,0)
    def test_tag_is_stable_within_attempt_and_changes_between_attempts(self):
        for name in ['claude-off','claude-automatic-5m','openai-off','openai-implicit-30m']:
            provider=POLICIES[name].provider;base=self.base(provider)
            a=POLICIES[name].request(base,'one');b=POLICIES[name].request(base,'one');c=POLICIES[name].request(base,'two')
            self.assertEqual(a,b);self.assertNotEqual(a['tools'][0]['description'],c['tools'][0]['description'])
            self.assertIn(hashlib.sha256(b'one').hexdigest(),a['tools'][0]['description'])
            self.assertEqual(base,self.base(provider))
    def test_first_cache_read_is_invalid_even_when_cache_is_enabled(self):
        for policy in ['claude-automatic-5m','openai-implicit-30m']:
            with self.assertRaises(ValueError):POLICIES[policy].validate_usage({'cached':80},first=True)
            POLICIES[policy].validate_usage({'cached':80},first=False)
    def test_unrequested_cache_lifetime_is_invalid_after_accounting(self):
        for policy,usage in [('claude-automatic-5m',{'cached':0,'write_1h':1}),
                             ('openai-implicit-30m',{'cached':0,'write_12h':1})]:
            with self.assertRaises(ValueError):POLICIES[policy].validate_usage(usage)
    def test_controlled_profile_cannot_start_a_live_attempt(self):
        plan=plan_data()
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'plan.json';file.write_text(json.dumps(plan))
            p=ControlledProfile(file,plan['schedule'][0])
            with self.assertRaises(ValueError):p.check(True,False)
            with self.assertRaises(ValueError):p.check(False,True)
    def test_old_codecs_remain_untagged(self):
        for provider in ['claude','openai']:
            self.assertFalse(self.base(provider)['tools'][0]['description'].startswith('[Study instance'))


class FixtureLedger(unittest.TestCase):
    def setup_ledger(self,folder,ceiling='5'):
        row=next(r for r in plan_data()['schedule'] if r['provider']=='claude')
        control={'row':row,'plan_sha256':'plan-hash'}
        ledger=PreparedBudget(folder/'fixture-budget.json',control,ceiling)
        task='controlled:'+row['attempt'];p=CATALOG['claude'];ledger.open_task(task,p,'source','workflow','fixture-provider')
        return ledger,task,p
    def test_consumed_scope_pending_usage_and_exhausted_budget_stop_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger,task,p=self.setup_ledger(Path(tmp))
            with self.assertRaises(ValueError):ledger.open_task(task,p,'source','workflow','fixture-provider')
            ledger.reserve_native(task,p,{},2048)
            with self.assertRaises(ValueError):ledger.reserve_native(task,p,{},2048)
        with tempfile.TemporaryDirectory() as tmp:
            ledger,task,p=self.setup_ledger(Path(tmp),'.01')
            with self.assertRaises(ValueError):ledger.reserve_native(task,p,{},2048)
            self.assertEqual(ledger.export()['requests'],[])
    def test_authorization_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger,task,p=self.setup_ledger(Path(tmp))
            data=ledger.export();data['authorization']['ceiling_usd']='1000';ledger.path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):ledger.reserve_native(task,p,{},2048)
    def test_rejected_first_cache_response_retains_settled_charge_and_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);ledger,task,p=self.setup_ledger(folder);calls=[];markers=[]
            def sender(body):
                calls.append(body)
                return 200,{'model':p.model,'usage':{'input_tokens':100,'output_tokens':10,'cache_read_input_tokens':80}},'fixture-id'
            native=NativeTransport(p,'',ledger,task,folder/'packets',sender)
            controlled=ControlledTransport(p,POLICIES['claude-automatic-5m'],'one',native,lambda valid,first:markers.append((valid,first)))
            with self.assertRaises(ValueError):controlled.send({'tools':[{'description':'d'}]},2048)
            with self.assertRaises(ValueError):controlled.send({'tools':[{'description':'d'}]},2048)
            self.assertEqual(len(calls),1);self.assertEqual(markers,[(False,True)])
            receipt=json.loads((folder/'packets/001/receipt.json').read_text())
            self.assertGreater(Decimal(receipt['estimated_usd']),0)
            self.assertIsNotNone(ledger.export()['requests'][0]['settled_usd'])
    def test_unpriced_usage_keeps_pending_reservation_and_raw_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);ledger,task,p=self.setup_ledger(folder)
            def sender(body):return 200,{'model':p.model,'usage':{'input_tokens':1,'output_tokens':1,'unpriced':1}},'fixture-id'
            native=NativeTransport(p,'',ledger,task,folder/'packets',sender)
            with self.assertRaises(RuntimeError):native.send({},2048)
            self.assertIsNone(ledger.export()['requests'][0]['settled_usd'])
            self.assertTrue((folder/'packets/001/response.json').exists())
            self.assertNotIn('estimated_usd',json.loads((folder/'packets/001/receipt.json').read_text()))
    def test_model_specific_calculators_match_saved_real_packets(self):
        for provider in ['claude','openai']:
            packet=ROOT/'results/native-python-pilot-20261211/summary'/(provider+'-ordinary')/'native-requests/001'
            response=json.loads((packet/'response.json').read_text());receipt=json.loads((packet/'receipt.json').read_text())
            normalized,cost=independent_charge(CATALOG[provider],response,2048)
            self.assertEqual(normalized,receipt['usage']);self.assertEqual(cost,Decimal(receipt['estimated_usd']))
    def test_preexisting_attempt_directory_is_never_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'old';out.mkdir();(out/'keep').write_text('preserve')
            with self.assertRaises(ValueError):run_task('not-read',{},out)
            self.assertEqual(list(out.iterdir()),[out/'keep'])


if __name__=='__main__':unittest.main()
