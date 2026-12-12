from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from audit import audit

ROOT = Path(__file__).resolve().parents[1]


class AuditTests(unittest.TestCase):
    def packet(self, root, mode='ordinary'):
        base = ROOT / 'results' / json.loads((ROOT / 'results/recordings.json').read_text())['current']
        if not base.exists(): base = ROOT / '.runs/reviewed-rehearsal'
        source = base / ('python-' + mode + '-ready')
        shutil.copytree(base/'source/fixtures/repository', root.parent/'source/fixtures/repository')
        for name in ['state.json', 'candidate-files.json', 'prepared-messages.jsonl', 'initial-files.json', 'mcp-calls.jsonl', 'supervisor-approvals.jsonl']:
            shutil.copyfile(source / name, root / name)
        return json.loads((root / 'state.json').read_text())

    def test_valid_record_reconstructs(self):
        for mode in ['ordinary', 'code']:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)/'case';root.mkdir(); self.packet(root, mode)
                self.assertTrue(audit(root, mode, 'ready')['passed'])

    def test_removed_check_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'case';root.mkdir(); state = self.packet(root)
            index = next(i for i,e in enumerate(state['events']) if e['event'] == 'check')
            state['events'].pop(index)
            for i,e in enumerate(state['events']): e['sequence'] = i
            (root / 'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError): audit(root, 'ordinary', 'ready')

    def test_stale_approval_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'case';root.mkdir(); state = self.packet(root)
            state['state']['approvals']['java-client'] = '0'*40
            (root / 'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError): audit(root, 'ordinary', 'ready')

    def test_candidate_changed_after_verification_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'case';root.mkdir(); self.packet(root)
            files = json.loads((root / 'candidate-files.json').read_text());files['service/search.py'] += '\n# altered\n'
            (root / 'candidate-files.json').write_text(json.dumps(files))
            with self.assertRaises(AssertionError): audit(root, 'ordinary', 'ready')

    def test_unlinked_code_operation_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'case';root.mkdir(); state = self.packet(root, 'code')
            next(e for e in state['events'] if e['event'] == 'attempt')['parent'] = 'forged-parent'
            (root / 'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError): audit(root, 'code', 'ready')

    def test_forged_prepared_cost_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'case';root.mkdir(); self.packet(root)
            p = root / 'prepared-messages.jsonl';rows=[json.loads(x) for x in p.read_text().splitlines()]
            rows[0]['external_provider_requests'] = 1
            p.write_text(''.join(json.dumps(x)+'\n' for x in rows))
            with self.assertRaises(AssertionError): audit(root, 'ordinary', 'ready')

    def test_removing_all_approval_events_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'case';root.mkdir();state=self.packet(root)
            state['events']=[e for e in state['events'] if e['event']!='fixture-approval']
            for i,e in enumerate(state['events']):e['sequence']=i
            (root/'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError):audit(root,'ordinary','ready')

    def test_false_individual_check_cannot_keep_passed_aggregate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'case';root.mkdir();state=self.packet(root)
            result=next(e['result'] for e in reversed(state['events']) if e['event']=='completed' and 'results' in e['result'])
            result['results'][0]['checks'][0]['passed']=False
            state['state']['verification']['results'][0]['checks'][0]['passed']=False
            (root/'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError):audit(root,'ordinary','ready')

    def test_forbidden_path_rejected_even_if_ingress_and_transcript_are_altered(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'case';root.mkdir();state=self.packet(root)
            attempt=next(e for e in state['events'] if e['event']=='attempt' and e['tool']=='read_file')
            old=dict(attempt['arguments']);attempt['arguments']['path']='../../approval.json'
            for wire in state['wire_calls']:
                if wire['receipt']==attempt['receipt']:wire['arguments']['path']='../../approval.json'
            (root/'mcp-calls.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in state['wire_calls']))
            p=root/'prepared-messages.jsonl';messages=[json.loads(x) for x in p.read_text().splitlines()]
            changed=False
            for message in messages:
                for block in message['response']['content']:
                    if not changed and block['type']=='tool_use' and block['name']=='read_file' and block['input']==old:
                        block['input']['path']='../../approval.json';changed=True
            assert changed
            p.write_text(''.join(json.dumps(x)+'\n' for x in messages))
            (root/'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError):audit(root,'ordinary','ready')

    def test_completion_cannot_be_moved_after_release_decision(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'case';root.mkdir();state=self.packet(root,'code')
            index=next(i for i,e in enumerate(state['events']) if e['event']=='completed' and 'results' in e['result'])
            state['events'].append(state['events'].pop(index))
            for i,e in enumerate(state['events']):e['sequence']=i
            (root/'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError):audit(root,'code','ready')

    def test_acceptance_checks_must_cover_the_actual_components(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'case';root.mkdir();state=self.packet(root,'code')
            for e in state['events']:
                if e['event']=='completed' and 'results' in e['result']:
                    for v in e['result']['results']:
                        for check in v['checks']:check['component']='unrelated-component'
                if e['event']=='completed' and 'evidence_kind' in e['result']:
                    e['result'].update(checks=[],passed=True)
            for v in state['state']['verification']['results']:
                for check in v['checks']:check['component']='unrelated-component'
            (root/'state.json').write_text(json.dumps(state))
            with self.assertRaises(AssertionError):audit(root,'code','ready')


if __name__ == '__main__': unittest.main()
