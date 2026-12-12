import base64
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from audit_live import audit

ROOT=Path(__file__).resolve().parent


class AuditorTests(unittest.TestCase):
    def packet(self, destination):
        source=ROOT/'.runs/live-comparison-20261210'
        if not source.exists(): source=ROOT/'results/live-20261210/comparison'
        data=json.loads((source/'results.json').read_text())
        data['tasks']=[next(t for t in data['tasks'] if t['client']=='python' and t['mode']==mode) for mode in ['ordinary','code']]
        shutil.copytree(source/'source',destination/'source')
        shutil.copy2(source/'configuration.json',destination/'configuration.json')
        (destination/'results.json').write_text(json.dumps(data))
        for task in data['tasks']:
            folder=destination/'tasks'/task['task_id'];folder.mkdir(parents=True)
            for name in ['provider.jsonl','state.json']:
                shutil.copy2(source/'tasks'/task['task_id']/name,folder/name)
        return data

    def test_missing_backend_check_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);data=self.packet(root)
            with redirect_stdout(io.StringIO()):audit(root)
            path=root/'tasks'/data['tasks'][0]['task_id']/'state.json'
            state=json.loads(path.read_text());state['events']=[e for e in state['events'] if e['event']!='check']
            path.write_text(json.dumps(state))
            with self.assertRaises(AssertionError):audit(root)

    def test_changed_provider_usage_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);data=self.packet(root)
            path=root/'tasks'/data['tasks'][0]['task_id']/'provider.jsonl'
            rows=[json.loads(line) for line in path.read_text().splitlines()]
            rows[0]['response']['usage']['output_tokens']+=10
            path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
            with self.assertRaises(AssertionError):audit(root)


if __name__=='__main__':unittest.main()
