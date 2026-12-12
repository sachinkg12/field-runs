from copy import deepcopy
from decimal import Decimal as D
import json
from pathlib import Path
import tempfile
import unittest

from controlled_smoke import SmokeBudget,SmokeProfile,SmokeAudit,check_authorization,digest,remaining_grants,initialize_live_journal,run,audit_sample,parent_amounts
from unittest.mock import patch
from credential_smoke import CATALOG
from tests.test_controlled_execution import plan_data
from reproduce import hashes


def preparation():
    plan=plan_data();rows=[r for r in plan['schedule'] if r['workload']=='summary'][:2]
    plan['smoke_attempts']=[r['attempt'] for r in rows]
    plan.update(purpose='cache-smoke-not-final-study',final_study_execution_enabled=False)
    raw=json.dumps(plan).encode()
    import hashlib
    plan_hash=hashlib.sha256(raw).hexdigest()
    auth={'protocol':'controlled-live-smoke-v1','kind':'fixture-provider','plan_sha256':plan_hash,
        'ceiling_usd':'2','overall_ceiling_usd':'20','grants':plan['smoke_attempts'],
        'source_sha256':'source','final_runs_enabled':False}
    return plan,raw,rows,auth


class SmokeFundingTests(unittest.TestCase):
    def test_scopes_cannot_expand_the_approved_sample_or_final_matrix(self):
        _,_,_,auth=preparation()
        for change in [{'ceiling_usd':'2.01'},{'overall_ceiling_usd':'21'},
                       {'final_runs_enabled':True},{'grants':auth['grants']*2},{'kind':'unknown'}]:
            a={**auth,**change}
            with self.subTest(change=change),self.assertRaises(ValueError):check_authorization(a,a['plan_sha256'])

    def setup_budget(self,folder,cap='2',row_index=0):
        plan,raw,rows,auth=preparation();auth['ceiling_usd']=cap
        row=rows[row_index];control={'row':row,'plan_sha256':auth['plan_sha256']}
        return SmokeBudget(folder/'journal.json',auth,control),rows,auth

    def test_pending_reservation_blocks_every_next_request_and_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));r=rows[0];p=CATALOG[r['provider']];task='controlled:'+r['attempt']
            b.open_task(task,p,'source','workflow','fixture-provider')
            b.reserve_native(task,p,{},2048)
            with self.assertRaises(ValueError):b.reserve_native(task,p,{},2048)
            b.close_task(task,'failed')
            next_budget=SmokeBudget(b.path,a,{'row':rows[1],'plan_sha256':a['plan_sha256']})
            with self.assertRaises(ValueError):next_budget.open_task('controlled:'+rows[1]['attempt'],CATALOG[rows[1]['provider']],'source','workflow','fixture-provider')

    def test_shared_spending_survives_a_new_budget_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));r=rows[0];p=CATALOG[r['provider']];task='controlled:'+r['attempt']
            b.open_task(task,p,'source','workflow','fixture-provider')
            identity,_=b.reserve_native(task,p,{},2048)
            b.settle(identity,D('.5'),{'input':1,'output':1,'cached':0});b.close_task(task,'finished')
            next_budget=SmokeBudget(b.path,a,{'row':rows[1],'plan_sha256':a['plan_sha256']})
            self.assertEqual(next_budget.export()['requests'][0]['settled_usd'],'0.5')

    def test_exhausted_cap_refuses_before_any_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp),'.01');r=rows[0];p=CATALOG[r['provider']];task='controlled:'+r['attempt']
            b.open_task(task,p,'source','workflow','fixture-provider')
            with self.assertRaises(ValueError):b.reserve_native(task,p,{},2048)
            self.assertEqual(b.export()['requests'],[])

    def test_wrong_order_source_or_evidence_kind_cannot_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp),row_index=1)
            with self.assertRaises(ValueError):b.open_task('controlled:'+rows[1]['attempt'],CATALOG[rows[1]['provider']],'source','workflow','fixture-provider')
        for source,kind in [('wrong','fixture-provider'),('source','actual-provider')]:
            with tempfile.TemporaryDirectory() as tmp:
                b,rows,a=self.setup_budget(Path(tmp));r=rows[0]
                with self.assertRaises(ValueError):b.open_task('controlled:'+r['attempt'],CATALOG[r['provider']],source,'workflow',kind)

    def test_consumed_task_and_halted_study_cannot_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));r=rows[0];p=CATALOG[r['provider']];task='controlled:'+r['attempt']
            b.open_task(task,p,'source','workflow','fixture-provider');b.close_task(task,'finished')
            with self.assertRaises(ValueError):b.open_task(task,p,'source','workflow','fixture-provider')
            b.halt('test failure');next_budget=SmokeBudget(b.path,a,{'row':rows[1],'plan_sha256':a['plan_sha256']})
            with self.assertRaises(ValueError):next_budget.open_task('controlled:'+rows[1]['attempt'],CATALOG[rows[1]['provider']],'source','workflow','fixture-provider')

    def test_funding_edit_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));data=b.export();data['authorization']['ceiling_usd']='20';b.path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):b.export()

    def test_settlement_over_reserve_keeps_the_charge_unresolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));r=rows[0];p=CATALOG[r['provider']];task='controlled:'+r['attempt']
            b.open_task(task,p,'source','workflow','fixture-provider');identity,_=b.reserve_native(task,p,{},2048)
            with self.assertRaises(ValueError):b.settle(identity,D('9'),{})
            self.assertIsNone(b.export()['requests'][0]['settled_usd'])

    def test_fixture_profile_cannot_be_relabelled_live(self):
        plan,raw,rows,auth=preparation();auth['source_sha256']=digest(hashes())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'plan.json';path.write_bytes(raw)
            with self.assertRaises(ValueError):SmokeProfile(path,rows[0],auth,Path(tmp)/'journal.json',True)
            profile=SmokeProfile(path,rows[0],auth,Path(tmp)/'journal.json',False)
            with self.assertRaises(ValueError):profile.check(True,False)
            with self.assertRaises(ValueError):profile.check(False,True)

    def test_deliberate_clean_stop_can_only_resume_unused_grants_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));r=rows[0];p=CATALOG[r['provider']]
            b.open_task('controlled:'+r['attempt'],p,'source','workflow','fixture-provider')
            b.close_task('controlled:'+r['attempt'],'finished')
            with self.assertRaises(ValueError):remaining_grants(a,b.path,False)
            self.assertEqual(remaining_grants(a,b.path,True),a['grants'][1:])
            b.halt('failure')
            with self.assertRaises(ValueError):remaining_grants(a,b.path,True)

    def test_live_allowance_cannot_fork_reset_or_replace_a_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);_,_,rows,a=preparation();a.update(kind='actual-provider',journal_id='one-ledger',journal_path=str(folder/'live.json'))
            control={'row':rows[0],'plan_sha256':a['plan_sha256']}
            with self.assertRaises(ValueError):SmokeBudget(folder/'live.json',a,control)
            initialize_live_journal(folder/'live.json',a)
            b=SmokeBudget(folder/'live.json',a,control)
            b.open_task('controlled:'+rows[0]['attempt'],CATALOG[rows[0]['provider']],'source','workflow','actual-provider')
            with self.assertRaises(ValueError):SmokeBudget(folder/'fork.json',a,control)
            with self.assertRaises(FileExistsError):initialize_live_journal(folder/'live.json',a)
            data=b.export();data['journal_id']='replacement';b.path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):b.export()
            b.path.unlink()
            with self.assertRaises(ValueError):SmokeBudget(folder/'live.json',a,control)
            with self.assertRaises(FileExistsError):initialize_live_journal(folder/'live.json',a)

    def test_failed_prior_task_blocks_the_next_task_even_without_pending_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            b,rows,a=self.setup_budget(Path(tmp));r=rows[0]
            b.open_task('controlled:'+r['attempt'],CATALOG[r['provider']],'source','workflow','fixture-provider')
            b.close_task('controlled:'+r['attempt'],'failed')
            next_budget=SmokeBudget(b.path,a,{'row':rows[1],'plan_sha256':a['plan_sha256']})
            with self.assertRaises(ValueError):next_budget.open_task('controlled:'+rows[1]['attempt'],CATALOG[rows[1]['provider']],'source','workflow','fixture-provider')

    def test_correct_record_followed_by_client_failure_stops_and_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);plan,raw,rows,a=preparation();a['source_sha256']=digest(hashes())
            file=folder/'plan.json';file.write_bytes(raw);authorization=folder/'authorization.json';authorization.write_text(json.dumps(a))
            called=[]
            def failed_workflow(provider,workload,mode,out,*,live,profile):
                out.mkdir();b=profile.budget(out,live);identity='controlled:'+profile.row['attempt']
                b.open_task(identity,CATALOG[provider],a['source_sha256'],'workflow','fixture-provider');b.close_task(identity,'failed');called.append(identity)
                return {'workflow_complete':True,'condition_valid':True,'accounting_complete':True,'client_returncode':1,
                    'usage':{'input':1,'output':1,'cached':0}}
            with patch('controlled_smoke.workflow',side_effect=failed_workflow):
                run(file,authorization,folder/'journal.json',folder/'out')
            self.assertEqual(len(called),1)
            self.assertTrue(json.loads((folder/'journal.json').read_text())['halted'])

    def test_independent_auditor_rejects_reordered_or_failed_predecessor_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);plan,raw,rows,a=preparation();a['source_sha256']=digest(hashes())
            (folder/'controlled-plan.json').write_bytes(raw);(folder/'smoke-authorization.json').write_text(json.dumps(a))
            tasks=[{'id':'controlled:'+r['attempt'],'model':r['model'],'evidence_kind':'fixture-provider',
                'source_sha256':a['source_sha256'],'status':'finished','control':{'row':r,'plan_sha256':a['plan_sha256']}} for r in rows]
            journal={'authorization':a,'native_tasks':tasks,'requests':[]}
            config={'controlled':{'row':rows[-1],'plan_sha256':a['plan_sha256']},'kind':'fixture-provider',
                'funding_sha256':digest(a),'source_sha256':hashes(),'task_id':tasks[-1]['id']}
            audit=SmokeAudit('fixture-provider');audit.folder=folder
            audit.validate_authorization(config,journal)
            bad=deepcopy(journal);bad['native_tasks'].reverse()
            with self.assertRaises(AssertionError):audit.validate_authorization(config,bad)

            bad=deepcopy(journal);bad['native_tasks'][0]['status']='failed'
            with self.assertRaises(AssertionError):audit.validate_authorization(config,bad)
            model=tasks[0]['model'];reserve=str((D(200000)*({'claude-sonnet-5-5':D(4),'gpt-6.2-sol':D(5)}[model])+D(2048)*10)/1000000)
            row={'id':'request-1','task_id':tasks[0]['id'],'model':model,'max_input_tokens':200000,
                'max_output_tokens':2048,'body_bytes':2,'reserved_usd':reserve,'settled_usd':'0.001'}
            for invalid in ['-5','NaN','Infinity','9']:
                bad=deepcopy(journal);bad['requests']=[{**row,'settled_usd':invalid}]
                with self.subTest(invalid=invalid),self.assertRaises(AssertionError):audit.validate_authorization(config,bad)
            bad=deepcopy(journal);bad['requests']=[{**row,'id':str(i),'settled_usd':'.5'} for i in range(4)]
            with self.assertRaises(AssertionError):audit.validate_authorization(config,bad)

    def test_aggregate_audit_rejects_a_reordered_or_rewritten_final_task_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,_,rows,a=preparation()
            tasks=[{'id':'controlled:'+r['attempt'],'status':'finished','model':r['model']} for r in rows]
            data={'authorization':a,'native_tasks':tasks,'requests':[]}
            folders=[root/'first',root/'second'];results=[]
            for i,folder in enumerate(folders):
                folder.mkdir();saved={**data,'native_tasks':tasks[:i+1]}
                (folder/'budget-journal.json').write_text(json.dumps(saved))
                results.append({'task_id':tasks[i]['id'],'estimated_usd':'0','workflow_complete':True,'client_returncode':0,'condition_valid':True})
            journal=root/'final.json';journal.write_text(json.dumps(data))
            with patch('controlled_smoke.audit',side_effect=results):self.assertEqual(audit_sample(folders,journal)['tasks'],2)
            for mutation in [lambda d:d['native_tasks'].reverse(),lambda d:d['native_tasks'][0].update(status='failed'),
                             lambda d:d['requests'].append({'id':'phantom','task_id':tasks[0]['id'],'settled_usd':'0'})]:
                bad=deepcopy(data);mutation(bad);journal.write_text(json.dumps(bad))
                with patch('controlled_smoke.audit',side_effect=results),self.assertRaises(AssertionError):audit_sample(folders,journal)

    def test_explicit_amendment_retains_predecessor_cost_and_full_pending_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            import hashlib
            folder=Path(tmp);_,_,rows,a=preparation()
            previous={'authorization':{'grants':['older-attempt']},'halted':True,'native_tasks':[{'status':'failed'}],
                'requests':[{'reserved_usd':'1','settled_usd':None},{'reserved_usd':'.2','settled_usd':'.1'}]}
            raw=json.dumps(previous).encode();path=folder/'previous.json';path.write_bytes(raw)
            a.update(ceiling_usd='1.5',parent_journal={'path':str(path),'sha256':hashlib.sha256(raw).hexdigest(),'known_usd':'.1','held_usd':'1'})
            row=rows[0];b=SmokeBudget(folder/'child.json',a,{'row':row,'plan_sha256':a['plan_sha256']})
            task='controlled:'+row['attempt'];p=CATALOG[row['provider']]
            b.open_task(task,p,'source','workflow','fixture-provider')
            with self.assertRaises(ValueError):b.reserve_native(task,p,{},2048)
            previous['requests'][0]['settled_usd']='0';path.write_text(json.dumps(previous))
            with self.assertRaises(ValueError):b.export()

    def test_actual_amendment_refuses_fixture_or_nested_predecessor(self):
        import hashlib
        for earlier_auth in [{'kind':'fixture-provider','grants':['old']},
                             {'kind':'actual-provider','grants':['old'],'parent_journal':{}}]:
            raw=json.dumps({'authorization':earlier_auth,'halted':True,'native_tasks':[],'requests':[]}).encode()
            auth={'kind':'actual-provider','grants':['new'],'ceiling_usd':'3',
                'parent_journal':{'sha256':hashlib.sha256(raw).hexdigest(),'known_usd':'0','held_usd':'0'}}
            with self.subTest(earlier_auth=earlier_auth),self.assertRaises(ValueError):parent_amounts(auth,raw)



if __name__=='__main__':unittest.main()
