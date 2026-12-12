from copy import deepcopy
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import tempfile
import shutil
import unittest
from unittest.mock import patch

from credential_smoke import CATALOG
from credential_smoke import keys
from controlled_final import StudyBudget,StudyProfile,StudyAudit,check_authorization,baseline_amounts,initialize_journal,run,audit_study
from controlled_smoke import digest,remaining_grants
from reproduce import hashes
from tests.test_controlled_execution import plan_data
from native_audit import audit as native_audit
from native_pilot import workflow,LegacyWorkflowProfile


def preparation(root,*,kind='fixture-provider',cap='20'):
    plan=plan_data();raw=json.dumps(plan).encode();path=root/'plan.json';path.write_bytes(raw)
    initial={'authorization':{'protocol':'controlled-live-smoke-v1','kind':kind,'grants':['initial']},
        'halted':True,'native_tasks':[{'id':'controlled:initial','status':'failed'}],
        'requests':[{'id':'initial-known','reserved_usd':'1','settled_usd':'.1'},
                    {'id':'initial-held','reserved_usd':'1','settled_usd':None}]}
    first=json.dumps(initial).encode();p0=root/'initial.json';p0.write_bytes(first)
    amendment={'authorization':{'protocol':'controlled-live-smoke-v1','kind':kind,'grants':['corrected'],
        'parent_journal':{'sha256':hashlib.sha256(first).hexdigest(),'known_usd':'.1','held_usd':'1'}},
        'native_tasks':[{'id':'controlled:corrected','status':'finished'}],
        'requests':[{'id':'corrected-known','reserved_usd':'1','settled_usd':'.2'}]}
    second=json.dumps(amendment).encode();p1=root/'amendment.json';p1.write_bytes(second)
    auth={'protocol':'controlled-final-v1','kind':kind,'plan_sha256':hashlib.sha256(raw).hexdigest(),
        'ceiling_usd':cap,'overall_ceiling_usd':'20','final_runs_enabled':True,'instruction':'fixture test instruction',
        'grants':[r['attempt'] for r in plan['schedule']],'output_limits':{'summary':2048,'coding':8192},
        'source_sha256':digest(hashes()),'baseline_known_usd':'.3','baseline_held_usd':'1',
        'prior_journals':[{'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in (p0,p1)]}
    if kind=='actual-provider':auth.update(journal_id='single-live-study',journal_path=str(root/'journal.json'))
    return plan,path,auth


class FinalFunding(unittest.TestCase):
    def test_both_sample_journals_are_counted_once_and_held_cost_is_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            _,_,auth=preparation(Path(tmp))
            self.assertEqual(baseline_amounts(auth),(D('.3'),D('1')))
            for mutation in [lambda a:a.update(baseline_known_usd='.2'),
                             lambda a:a.update(baseline_held_usd='0'),
                             lambda a:a['grants'].__setitem__(0,'initial'),
                             lambda a:a['prior_journals'].reverse()]:
                bad=deepcopy(auth);mutation(bad)
                with self.subTest(mutation=mutation),self.assertRaises((ValueError,KeyError)):baseline_amounts(bad)

    def test_actual_study_refuses_fixture_baselines_and_mutated_journals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,_,auth=preparation(root)
            auth['kind']='actual-provider'
            with self.assertRaises(ValueError):baseline_amounts(auth)
            auth['kind']='fixture-provider';(root/'initial.json').write_text('{}')
            with self.assertRaises(ValueError):baseline_amounts(auth)

    def test_authorization_refuses_extra_budget_missing_grants_or_wrong_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            _,_,auth=preparation(Path(tmp))
            check_authorization(auth,auth['plan_sha256'])
            for change in [{'ceiling_usd':'21'},{'ceiling_usd':'NaN'},{'final_runs_enabled':False},
                           {'grants':auth['grants'][:-1]},{'grants':auth['grants'][:1]*64},
                           {'output_limits':{'summary':8192,'coding':8192}},{'prior_journals':[]}]:
                bad={**auth,**change}
                with self.subTest(change=change),self.assertRaises(ValueError):check_authorization(bad,auth['plan_sha256'])

    def budget(self,root,cap='20'):
        plan,path,auth=preparation(root,cap=cap);row=plan['schedule'][0]
        b=StudyBudget(root/'journal.json',auth,{'row':row,'plan_sha256':auth['plan_sha256']})
        task='controlled:'+row['attempt'];p=CATALOG[row['provider']]
        b.open_task(task,p,auth['source_sha256'],'workflow','fixture-provider')
        return b,task,p,plan,auth

    def test_request_limit_matches_its_job_and_shared_baseline_can_refuse_spending(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,task,p,plan,auth=self.budget(Path(tmp))
            limit={'summary':2048,'coding':8192}[b.control['row']['workload']]
            for invalid in [limit+1,True,0,2048 if limit==8192 else 8192]:
                with self.subTest(invalid=invalid),self.assertRaises(ValueError):b.reserve_native(task,p,{},invalid)
            identity,_=b.reserve_native(task,p,{},limit)
            with self.assertRaises(ValueError):b.reserve_native(task,p,{},limit)
            b.settle(identity,D('.01'),{});b.close_task(task,'finished')
            next_row=plan['schedule'][1]
            next_budget=StudyBudget(b.path,auth,{'row':next_row,'plan_sha256':auth['plan_sha256']})
            self.assertEqual(next_budget.export()['requests'][0]['settled_usd'],'0.01')
        with tempfile.TemporaryDirectory() as tmp:
            b,task,p,_,_=self.budget(Path(tmp),cap='1.4')
            with self.assertRaises(ValueError):b.reserve_native(task,p,{}, {'summary':2048,'coding':8192}[b.control['row']['workload']])
            self.assertEqual(b.export()['requests'],[])

    def test_live_journal_cannot_be_forked_deleted_or_initialized_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);plan,_,auth=preparation(root,kind='actual-provider')
            control={'row':plan['schedule'][0],'plan_sha256':auth['plan_sha256']}
            with self.assertRaises(ValueError):StudyBudget(root/'journal.json',auth,control)
            initialize_journal(root/'journal.json',auth)
            StudyBudget(root/'journal.json',auth,control)
            with self.assertRaises(ValueError):StudyBudget(root/'fork.json',auth,control)
            with self.assertRaises(FileExistsError):initialize_journal(root/'journal.json',auth)
            (root/'journal.json').unlink()
            with self.assertRaises(ValueError):StudyBudget(root/'journal.json',auth,control)
            with self.assertRaises(FileExistsError):initialize_journal(root/'journal.json',auth)

    def test_live_mode_requires_live_evidence_and_frozen_grant_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);plan,path,auth=preparation(root);row=plan['schedule'][0]
            with self.assertRaises(ValueError):StudyProfile(path,row,auth,root/'journal.json',True)
            bad=deepcopy(auth);bad['grants'].reverse()
            with self.assertRaises(ValueError):StudyProfile(path,row,bad,root/'journal.json',False)
            p=StudyProfile(path,row,auth,root/'journal.json',False)
            with self.assertRaises(ValueError):p.check(True,False)
            with self.assertRaises(ValueError):p.check(False,True)

    def test_incorrect_result_halts_without_running_the_next_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);plan,path,auth=preparation(root);authorization=root/'authorization.json';authorization.write_text(json.dumps(auth))
            called=[]
            def incorrect(provider,workload,mode,out,*,live,profile):
                out.mkdir();b=profile.budget(out,live);task='controlled:'+profile.row['attempt']
                b.open_task(task,CATALOG[provider],auth['source_sha256'],'workflow','fixture-provider')
                b.close_task(task,'finished');called.append(task)
                return {'workflow_complete':False,'condition_valid':True,'accounting_complete':True,
                    'client_returncode':0,'usage':{'cached':0}}
            with patch('controlled_final.workflow',side_effect=incorrect):run(path,authorization,root/'journal.json',root/'out')
            self.assertEqual(len(called),1)
            self.assertTrue(json.loads((root/'journal.json').read_text())['halted'])
            with self.assertRaises(ValueError):remaining_grants(auth,root/'journal.json',True)

    def test_corrupt_current_charge_cannot_create_artificial_budget_headroom(self):
        for cost in ['-100','NaN','Infinity','9']:
            with tempfile.TemporaryDirectory() as tmp:
                b,task,p,_,_=self.budget(Path(tmp),cap='2.5')
                limit={'summary':2048,'coding':8192}[b.control['row']['workload']]
                identity,_=b.reserve_native(task,p,{},limit);b.settle(identity,D('.01'),{})
                data=b.export();data['requests'][0]['settled_usd']=cost;b.path.write_text(json.dumps(data))
                before=b.path.read_bytes()
                with self.subTest(cost=cost),self.assertRaises(ValueError):b.reserve_native(task,p,{},limit)
                self.assertEqual(b.path.read_bytes(),before)

    def test_workflow_needs_only_its_selected_provider_key_and_checks_before_opening_a_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=root/'keys.env'
            env.write_text('ANTHROPIC_API_KEY=dummy-claude\nOPENAI_API_KEY=dummy-openai\n')
            self.assertEqual(keys(env,required=('ANTHROPIC_API_KEY',)),{'ANTHROPIC_API_KEY':'dummy-claude'})
            self.assertEqual(keys(env,required=('OPENAI_API_KEY',)),{'OPENAI_API_KEY':'dummy-openai'})
            with self.assertRaises(ValueError):keys(env)
            profile=LegacyWorkflowProfile()
            with patch('native_pilot.keys',return_value={'ANTHROPIC_API_KEY':'dummy'}) as lookup:
                self.assertEqual(profile.credential(CATALOG['claude']),'dummy')
                lookup.assert_called_once_with(required=('ANTHROPIC_API_KEY',))
            with patch('native_pilot.keys',side_effect=ValueError('missing selected credential')),patch.object(profile,'budget') as budget:
                with self.assertRaises(ValueError):workflow('claude','summary','ordinary',root/'never-created',live=True,profile=profile)
                budget.assert_not_called();self.assertFalse((root/'never-created').exists())


class FinalIndependentAudit(unittest.TestCase):
    def evidence(self,root):
        plan,_,auth=preparation(root)
        (root/'controlled-plan.json').write_text(json.dumps(plan));(root/'study-authorization.json').write_text(json.dumps(auth))
        for i,ref in enumerate(auth['prior_journals']):(root/f'prior-budget-{i}.json').write_bytes(Path(ref['path']).read_bytes())
        row=plan['schedule'][0];control={'row':row,'plan_sha256':auth['plan_sha256']}
        task={'id':'controlled:'+row['attempt'],'control':control,'model':row['model'],
            'source_sha256':auth['source_sha256'],'status':'finished','evidence_kind':'fixture-provider'}
        config={'controlled':control,'kind':'fixture-provider','funding_sha256':digest(auth),
            'source_sha256':hashes(),'task_id':task['id']}
        journal={'authorization':auth,'native_tasks':[task],'requests':[]}
        return plan,auth,config,journal

    def test_auditor_reconstructs_baseline_and_rejects_wrong_cost_limit_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,auth,config,journal=self.evidence(root)
            auditor=StudyAudit('fixture-provider');auditor.folder=root;auditor.validate_authorization(config,journal)
            task=journal['native_tasks'][0];model=task['model'];limit={'summary':2048,'coding':8192}[task['control']['row']['workload']]
            reserve=(D(200000)*{'claude-sonnet-5-5':D(4),'gpt-6.2-sol':D(5)}[model]+D(limit)*10)/1000000
            request={'id':'request','task_id':task['id'],'model':model,'max_input_tokens':200000,'max_output_tokens':limit,
                'body_bytes':2,'reserved_usd':str(reserve),'settled_usd':'.001'}
            good=deepcopy(journal);good['requests']=[request];auditor.validate_authorization(config,good)
            for mutation in [lambda d:d['requests'][0].update(settled_usd='-1'),
                             lambda d:d['requests'][0].update(settled_usd='NaN'),
                             lambda d:d['requests'][0].update(reserved_usd='.01'),
                             lambda d:d['requests'][0].update(max_output_tokens=1),
                             lambda d:d['requests'][0].update(task_id='phantom'),
                             lambda d:d['native_tasks'][0].update(source_sha256='wrong')]:
                bad=deepcopy(good);mutation(bad)
                with self.subTest(mutation=mutation),self.assertRaises((AssertionError,KeyError)):auditor.validate_authorization(config,bad)
            (root/'prior-budget-0.json').write_text('{}')
            with self.assertRaises(AssertionError):auditor.validate_authorization(config,journal)

    def test_aggregate_rejects_uncovered_zero_cost_requests_and_edited_task_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,auth,config,journal=self.evidence(root)
            packet=root/'packet';packet.mkdir()
            for i in range(2):(packet/f'prior-budget-{i}.json').write_bytes((root/f'prior-budget-{i}.json').read_bytes())
            (packet/'budget-journal.json').write_text(json.dumps(journal))
            final=root/'final.json';final.write_text(json.dumps(journal))
            result={'task_id':config['task_id'],'estimated_usd':'0','workflow_complete':True,'client_returncode':0,'condition_valid':True}
            with patch('controlled_final.audit',return_value=result):
                report=audit_study([packet],final)
                self.assertEqual(report['combined_known_estimated_usd'],'0.3')
                self.assertFalse(report['realized_study_balance_claimed'])
                self.assertFalse(report['combined_accounting_complete'])
                for mutation in [lambda d:d['requests'].append({'id':'phantom','task_id':config['task_id'],'settled_usd':'0'}),
                                 lambda d:d['native_tasks'][0].update(status='failed')]:
                    bad=deepcopy(journal);mutation(bad);final.write_text(json.dumps(bad))
                    with self.assertRaises(AssertionError):audit_study([packet],final)

    def test_unpriced_failure_must_keep_the_full_unresolved_reservation(self):
        source=Path(__file__).resolve().parents[1]/'results/native-python-pilot-20261211/summary/claude-ordinary'
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'copied-record';shutil.copytree(source,folder)
            packet=sorted((folder/'native-requests').glob('[0-9][0-9][0-9]'))[-1]
            response=json.dumps({'error':{'type':'offline-test-validation-error'}}).encode();(packet/'response.json').write_bytes(response)
            receipt=json.loads((packet/'receipt.json').read_text())
            receipt.update(status=400,error_type='ValueError',response_sha256=hashlib.sha256(response).hexdigest())
            receipt.pop('usage');receipt.pop('estimated_usd');(packet/'receipt.json').write_text(json.dumps(receipt))
            events=[json.loads(line) for line in (folder/'client-events.jsonl').read_text().splitlines()]
            last=max(i for i,e in enumerate(events) if e['event']=='model-response');events.pop(last)
            (folder/'client-events.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in events))
            execution=json.loads((folder/'execution.json').read_text());execution['client_returncode']=1
            (folder/'execution.json').write_text(json.dumps(execution))
            journal=json.loads((folder/'budget-journal.json').read_text())
            row=next(r for r in journal['requests'] if r['id']==receipt['journal_id']);row['settled_usd']=None;row.pop('usage')
            config=json.loads((folder/'configuration.json').read_text())
            next(t for t in journal['native_tasks'] if t['id']==config['task_id'])['status']='failed'
            (folder/'budget-journal.json').write_text(json.dumps(journal))
            result=native_audit(folder)
            self.assertFalse(result['accounting_complete'])
            row['settled_usd']='0';(folder/'budget-journal.json').write_text(json.dumps(journal))
            with self.assertRaisesRegex(AssertionError,'Unpriced response must retain'):native_audit(folder)


if __name__=='__main__':unittest.main()
