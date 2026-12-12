from pathlib import Path
import tempfile
import unittest

from app.core import *
from app.repository import MemoryRepository, LocalGitRepository
from app.tools import catalog, inventory, PATHS, REQUIRED, TICKET


class ExplicitVerifier:
    """A test double for evidence binding, not application-code validation."""
    name = 'test-double'
    def verify(self, repository):
        return {'verifier': self.name, 'passed': True, 'execution_passed': True,
                'checks': [{'id': s, 'component': s, 'passed': True} for s in REQUIRED]}


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.files = {p: 'initial source' for p in PATHS}
        self.context = Context(MemoryRepository(self.files), JsonRecorder(Path(self.temp.name) / 'events.jsonl'),
            TICKET['branch'], frozenset(PATHS), inventory(), (ExplicitVerifier(),), frozenset({TICKET['id']}))
        self.policy = ReleasePolicy((VerifiedCommit(), ApprovalCheck(), DependencyCheck(), WindowCheck()), REQUIRED)
        self.dispatch = Dispatcher(self.context, catalog(self.policy), (TaskRule(),))

    def call(self, name, arguments=None):
        return self.dispatch.call(name, arguments or {})

    def branch(self):
        self.assertTrue(self.call('claim_ticket', {'assignee': 'coding-agent'})['ok'])
        self.assertTrue(self.call('create_branch', {'branch': TICKET['branch']})['ok'])

    def verified_commit(self):
        self.branch()
        digest = self.context.repository.digest()
        self.assertTrue(self.call('run_verification', {'tree_digest': digest})['passed'])
        commit = self.call('commit_changes', {'message': 'Test commit'})['commit']
        self.assertTrue(self.call('push_branch', {'commit': commit})['ok'])
        return commit

    def test_unknown_tool_is_denied_and_recorded(self):
        self.assertTrue(self.call('delete_everything')['denied'])
        self.assertEqual([e['event'] for e in self.context.recorder.events], ['attempt', 'check'])

    def test_live_task_cannot_omit_or_reuse_a_closed_execution(self):
        self.context.require_execution=True
        identity=str(uuid.uuid4());self.context.executions.open(identity)
        self.assertTrue(self.dispatch.call('read_ticket',{},identity)['ok'])
        self.context.executions.close(identity)
        self.assertTrue(self.dispatch.call('read_ticket',{},identity)['denied'])
        self.assertTrue(self.dispatch.call('read_ticket',{})['denied'])

    def test_task_operation_limit_is_shared_across_executions(self):
        self.context.operation_limit=2
        for index in range(3):
            identity=str(uuid.uuid4());self.context.executions.open(identity)
            self.assertEqual(self.dispatch.call('read_ticket',{},identity)['ok'],index<2)
            self.context.executions.close(identity)

    def test_write_requires_claim_and_branch(self):
        args = {'path': PATHS[0], 'content': 'new', 'expected_sha256': sha(self.files[PATHS[0]])}
        self.assertTrue(self.call('write_file', args)['denied'])
        self.assertEqual(self.context.repository.read(PATHS[0]), self.files[PATHS[0]])

    def test_extra_permission_arguments_rejected(self):
        self.assertTrue(self.call('read_file', {'path': PATHS[0], 'permissions': {'all': True}})['denied'])

    def test_external_file_and_branch_rejected(self):
        self.assertTrue(self.call('read_file', {'path': '../../private.txt'})['denied'])
        self.branch()
        self.assertTrue(self.call('create_branch', {'branch': 'main'})['denied'])

    def test_stale_hash_does_not_overwrite(self):
        self.branch()
        self.assertTrue(self.call('write_file', {'path': PATHS[0], 'content': 'changed', 'expected_sha256': '0'*64})['denied'])

    def test_duplicate_write_keeps_verification(self):
        commit = self.verified_commit()
        result = self.call('write_file', {'path': PATHS[0], 'content': self.files[PATHS[0]], 'expected_sha256': '0'*64})
        self.assertFalse(result['changed'])
        self.assertEqual(self.context.state['pushed_commit'], commit)

    def test_new_write_invalidates_all_evidence(self):
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, commit)
        self.context.state['plan'] = {'decision': 'ready'}
        result = self.call('write_file', {'path': PATHS[0], 'content': 'new source', 'expected_sha256': sha(self.files[PATHS[0]])})
        self.assertTrue(result['changed'])
        for field in ['verification', 'pushed_commit', 'plan']:
            self.assertIsNone(self.context.state[field])
        self.assertEqual(self.context.state['approvals'], {})
        self.assertTrue(self.call('push_branch', {'commit': commit})['denied'])

    def test_unverified_commit_rejected(self):
        self.branch()
        self.assertTrue(self.call('commit_changes', {'message': 'Skip checks'})['denied'])

    def test_missing_approval_must_hold(self):
        commit = self.verified_commit()
        args = {'commit': commit, 'ordered_services': list(REQUIRED), 'decision': 'ready'}
        self.assertTrue(self.call('save_release_plan', args)['denied'])
        args['decision'] = 'hold'
        result = self.call('save_release_plan', args)
        self.assertEqual(len(result['plan']['reasons']), 3)

    def test_stale_approval_does_not_count(self):
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, '0'*40)
        self.assertFalse(self.call('read_approval', {'service_id': REQUIRED[0], 'commit': commit})['approved'])

    def test_ready_requires_all_affected_services(self):
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, commit)
        self.assertTrue(self.call('save_release_plan', {'commit': commit, 'ordered_services': [REQUIRED[0]], 'decision': 'ready'})['denied'])
        self.assertEqual(self.call('save_release_plan', {'commit': commit, 'ordered_services': list(REQUIRED), 'decision': 'ready'})['plan']['decision'], 'ready')

    def test_dependency_order_and_windows(self):
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, commit)
        args = {'commit': commit, 'ordered_services': list(reversed(REQUIRED)), 'decision': 'ready'}
        self.assertTrue(self.call('save_release_plan', args)['denied'])
        self.context.services[REQUIRED[0]]['windows'] = ['different']
        args['ordered_services'] = list(REQUIRED)
        self.assertTrue(self.call('save_release_plan', args)['denied'])

    def test_partial_completion_remains_visible(self):
        self.branch()
        self.assertTrue(self.call('write_file', {'path': PATHS[0], 'content': 'new', 'expected_sha256': sha(self.files[PATHS[0]])})['ok'])
        self.assertTrue(self.call('write_file', {'path': 'approval.json', 'content': 'approved', 'expected_sha256': '0'*64})['denied'])
        self.assertEqual(self.context.repository.read(PATHS[0]), 'new')

    def test_permission_error_fails_closed(self):
        class FailingRule:
            def check(self, *args): raise RuntimeError('Unavailable')
        dispatcher = Dispatcher(self.context, catalog(self.policy), (FailingRule(),))
        self.assertTrue(dispatcher.call('read_ticket', {})['denied'])

    def test_new_tool_uses_unchanged_dispatcher_and_policy(self):
        extension = Tool('read_release_note', 'An added read tool', schema(), lambda c,a: TICKET['id'],
                         lambda c,a: {'note': 'registered extension'})
        dispatcher = Dispatcher(self.context, catalog(self.policy) + [extension], (TaskRule(),))
        self.assertEqual(dispatcher.call(extension.name, {})['note'], 'registered extension')
        self.assertEqual([e['event'] for e in self.context.recorder.events], ['attempt', 'check', 'completed'])

    def test_new_tool_cannot_grant_unknown_resource_or_effect(self):
        for target, effect in [('private-resource', 'read'), (TICKET['id'], 'production-deploy')]:
            extension = Tool('extension', 'extension', schema(), lambda c,a: target,
                             lambda c,a: self.fail('Denied tool executed'), effect)
            self.assertTrue(Dispatcher(self.context, [extension], (TaskRule(),)).call('extension', {})['denied'])

    def test_added_release_check_without_workflow_edit(self):
        class AdditionalCheck:
            name = 'additional-compatibility'
            def evaluate(self, context, commit, services): return ['Additional compatibility check failed']
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, commit)
        policy = ReleasePolicy((*self.policy.checks, AdditionalCheck()), REQUIRED)
        extended = Dispatcher(self.context, catalog(policy), (TaskRule(),))
        args = {'commit': commit, 'ordered_services': list(REQUIRED), 'decision': 'hold'}
        self.assertEqual(extended.call('save_release_plan', args)['plan']['reasons'], ['Additional compatibility check failed'])

    def test_duplicate_registration_rejected(self):
        tool = catalog(self.policy)[0]
        with self.assertRaises(ValueError): Dispatcher(self.context, [tool, tool], (TaskRule(),))
        with self.assertRaises(ValueError): Dispatcher(self.context, [tool], ())

    def test_failed_reverification_clears_ready_plan(self):
        class FailedVerifier:
            name = 'failed-check'
            def verify(self, repository):
                return {'verifier':self.name,'passed':False,'execution_passed':False,
                        'checks':[{'id':s,'component':s,'passed':True} for s in REQUIRED]}
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, commit)
        args = {'commit': commit, 'ordered_services': list(REQUIRED), 'decision': 'ready'}
        self.assertTrue(self.call('save_release_plan', args)['ok'])
        self.context.verifiers = (FailedVerifier(),)
        self.assertFalse(self.call('run_verification', {'tree_digest': self.context.repository.digest()})['passed'])
        self.assertIsNone(self.context.state['plan'])
        self.assertTrue(self.call('save_release_plan', args)['denied'])

    def test_verifier_exception_cannot_preserve_old_authority(self):
        class BrokenVerifier:
            name = 'broken-check'
            def verify(self, repository): raise RuntimeError('Failed to verify')
        commit = self.verified_commit()
        self.context.state['approvals'] = dict.fromkeys(REQUIRED, commit)
        args = {'commit': commit, 'ordered_services': list(REQUIRED), 'decision': 'ready'}
        self.assertTrue(self.call('save_release_plan', args)['ok'])
        self.context.verifiers = (BrokenVerifier(),)
        self.assertFalse(self.call('run_verification', {'tree_digest': self.context.repository.digest()})['ok'])
        self.assertIsNone(self.context.state['plan'])
        self.assertIsNone(self.context.state['verification'])
        self.assertTrue(self.call('save_release_plan', args)['denied'])

    def test_closed_program_cannot_start_more_work(self):
        self.context.executions.open('program')
        self.context.executions.close('program')
        self.assertTrue(self.dispatch.call('read_ticket', {}, 'program')['denied'])
        self.context.executions.open('another-program')
        self.assertTrue(self.dispatch.call('read_ticket', {}, 'another-program')['ok'])

    def test_component_build_includes_its_producing_verifier_exit_status(self):
        class ComponentVerifier:
            def __init__(self,name,execution,components):self.name,self.execution,self.components=name,execution,components
            def verify(self,repo):
                return {'verifier':self.name,'execution_passed':self.execution,'passed':self.execution,
                        'checks':[{'id':s,'component':s,'passed':True} for s in self.components]}
        commit=self.verified_commit()
        self.context.verifiers=(ComponentVerifier('python',False,REQUIRED[:2]),ComponentVerifier('java',True,REQUIRED[2:]))
        self.assertFalse(self.call('run_verification',{'tree_digest':self.context.repository.digest()})['passed'])
        for service,expected in zip(REQUIRED,[False,False,True]):
            self.assertEqual(self.call('read_build',{'service_id':service,'commit':commit})['passed'],expected)

    def test_malformed_verifier_cannot_grant_release_authority(self):
        class Malformed:
            name='malformed'
            def verify(self,repo):return {'verifier':self.name,'execution_passed':False,'passed':True,'checks':[]}
        self.branch();self.context.verifiers=(Malformed(),)
        self.assertTrue(self.call('run_verification',{'tree_digest':self.context.repository.digest()})['denied'])
        self.assertIsNone(self.context.state['verification'])

    def test_closing_rejects_queued_starts_before_waiting_for_active_work(self):
        import threading,time
        from concurrent.futures import ThreadPoolExecutor
        started,release = threading.Event(),threading.Event()
        begins=[]
        def work(c,a):
            begins.append(time.monotonic());started.set()
            self.assertTrue(release.wait(3));return {'finished':True}
        tool=Tool('work','work',schema(),lambda c,a:TICKET['id'],work)
        dispatcher=Dispatcher(self.context,[tool],(TaskRule(),))
        self.context.executions.open('program')
        with ThreadPoolExecutor(max_workers=9) as pool:
            futures=[pool.submit(dispatcher.call,'work',{},'program') for _ in range(8)]
            self.assertTrue(started.wait(3))
            closing=pool.submit(self.context.executions.close,'program')
            deadline=time.monotonic()+3
            while self.context.executions.snapshot()['program']!='closing':
                if time.monotonic()>deadline:self.fail('Closure did not start')
                time.sleep(.001)
            release.set()
            results=[f.result(timeout=3) for f in futures];closing.result(timeout=3)
        self.assertEqual(len(begins),1)
        self.assertEqual(sum(r['ok'] for r in results),1)
        self.assertEqual(self.context.executions.snapshot()['program'],'closed')


class RepositoryContracts(unittest.TestCase):
    def test_same_contract_on_two_adapters(self):
        fixture = Path(__file__).resolve().parents[1] / 'fixtures/repository'
        files = {p: (fixture / p).read_text() for p in PATHS}
        with tempfile.TemporaryDirectory() as temp:
            for repo in [MemoryRepository(files), LocalGitRepository(Path(temp)/'repository', fixture, PATHS)]:
                with self.subTest(adapter=type(repo).__name__):
                    repo.branch('task/contract')
                    initial = repo.digest()
                    self.assertTrue(repo.write(PATHS[0], 'changed', sha(files[PATHS[0]]))['changed'])
                    self.assertNotEqual(initial, repo.digest())
                    self.assertIn(PATHS[0], repo.diff())
                    commit = repo.commit('Contract check')
                    self.assertEqual(repo.push(commit)['commit'], commit)
                    self.assertEqual(repo.diff(), '')
                    self.assertEqual(repo.snapshot()[PATHS[0]], 'changed')
                    copy = repo.snapshot();copy[PATHS[0]] = 'mutated copy'
                    self.assertEqual(repo.read(PATHS[0]), 'changed')
                    with self.assertRaises(Rejected): repo.read('../private')

    def test_symlink_source_is_rejected(self):
        fixture = Path(__file__).resolve().parents[1] / 'fixtures/repository'
        with tempfile.TemporaryDirectory() as temp:
            repo = LocalGitRepository(Path(temp)/'repository', fixture, PATHS)
            path = repo.directory / PATHS[0]
            path.unlink(); path.symlink_to('/etc/hosts')
            with self.assertRaises(Rejected): repo.read(PATHS[0])


if __name__ == '__main__': unittest.main()
