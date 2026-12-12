import importlib.util
import json
import hashlib
import gzip
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('checks',ROOT/'scripts/verify_repository.py')
checks=importlib.util.module_from_spec(spec);spec.loader.exec_module(checks)


class RepositoryChecks(unittest.TestCase):
    def tree(self,directory):
        root=Path(directory);experiment=root/'experiments/example';experiment.mkdir(parents=True)
        (experiment/'README.md').write_text('Example')
        (experiment/'LICENSE').write_text('Example license')
        (experiment/'run.py').write_text('print(1)')
        metadata={'id':'example','commands':{'verify':{'argv':['python3','run.py'],'provider_free':True}}}
        (experiment/'experiment.json').write_text(json.dumps(metadata))
        (root/'experiments.json').write_text(json.dumps({'experiments':[{'id':'example','path':'experiments/example'}]}))
        return root,experiment,metadata

    def test_missing_script_cannot_be_advertised_as_runnable(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,metadata=self.tree(temp)
            self.assertEqual(checks.validate_catalog(root),1)
            (experiment/'run.py').unlink()
            with self.assertRaisesRegex(ValueError,'missing'):checks.validate_catalog(root)

    def test_paid_command_is_rejected_by_shared_automation(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,metadata=self.tree(temp)
            metadata['commands']['verify']['provider_free']=False
            (experiment/'experiment.json').write_text(json.dumps(metadata))
            with self.assertRaisesRegex(ValueError,'paid'):checks.validate_catalog(root)

    def test_real_key_shape_fails_without_echoing_the_value(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,metadata=self.tree(temp)
            self.assertGreater(checks.scan_files(root),0)
            value='sk-ant-'+'x'*40
            (experiment/'unsafe.txt').write_text(value)
            with self.assertRaises(ValueError) as error:checks.scan_files(root)
            self.assertNotIn(value,str(error.exception))
            self.assertIn('provider credential',str(error.exception))

    def test_compressed_recordings_are_checked_for_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,_=self.tree(temp)
            (experiment/'recording.json.gz').write_bytes(gzip.compress(('sk-ant-'+'x'*40).encode()))
            with self.assertRaisesRegex(ValueError,'provider credential'):checks.scan_files(root)

    def test_git_excluded_local_files_are_not_part_of_the_public_scan(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,_=self.tree(temp)
            subprocess.run(['git','init','-q',str(root)],check=True)
            (root/'.gitignore').write_text('local-only.txt\n')
            private=root/'local-only.txt';private.write_text('sk-ant-'+'x'*40)
            self.assertGreater(checks.scan_files(root),0)
            subprocess.run(['git','-C',str(root),'add','--force','local-only.txt'],check=True)
            with self.assertRaisesRegex(ValueError,'provider credential'):checks.scan_files(root)

    def test_changed_recorded_evidence_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,metadata=self.tree(temp)
            data=experiment/'recorded.json';data.write_text('{"value":1}')
            expected=hashlib.sha256(data.read_bytes()).hexdigest()
            (experiment/'recorded-files.sha256').write_text(expected+'  recorded.json\n')
            self.assertEqual(checks.verify_recorded_files(root),1)
            data.write_text('{"value":2}')
            with self.assertRaisesRegex(ValueError,'Recorded file changed'):checks.verify_recorded_files(root)

    def test_venue_name_in_prose_is_rejected_but_a_checksum_substring_is_not(self):
        with tempfile.TemporaryDirectory() as temp:
            root,experiment,_=self.tree(temp)
            policy=SimpleNamespace(stdout='ExampleVenue')
            with patch.object(checks.subprocess,'run',return_value=policy):
                (experiment/'package-lock.json').write_text('{"integrity":"sha512-abcExampleVenueXYZ=="}')
                self.assertGreater(checks.scan_files(root),0)
                (experiment/'README.md').write_text('A submission to ExampleVenue.')
                with self.assertRaisesRegex(ValueError,'venue-specific'):checks.scan_files(root)


if __name__=='__main__':unittest.main()
