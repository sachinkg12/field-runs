import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('pre_push',ROOT/'scripts/pre_push.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class RequiredResults(unittest.TestCase):
    def test_prepared_reply_check_cannot_replace_required_live_measurement(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            metadata={'required_results':[{'path':'summary.json','equals':{'kind':'paid','tasks':216}}]}
            (root/'summary.json').write_text(json.dumps({'kind':'paid','tasks':216}))
            module.required_results(root,metadata)
            (root/'summary.json').write_text(json.dumps({'kind':'prepared_rehearsal','tasks':216}))
            with self.assertRaisesRegex(RuntimeError,'kind'):module.required_results(root,metadata)


if __name__=='__main__':unittest.main()
