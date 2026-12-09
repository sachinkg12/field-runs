import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("live_config", ROOT / "scripts/live-config.py")
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

class LiveConfigurationTest(unittest.TestCase):
    def test_values_are_literal_and_only_application_settings_are_loaded(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            path = Path(directory) / ".env"
            path.write_text('OPENAI_API_KEY="fixture-key"\nSTUDIO_MODEL=$(touch forbidden)\nHOME=/unwanted\n')
            env = config.environment(path)
            self.assertEqual(env["STUDIO_MODEL"], "$(touch forbidden)")
            self.assertNotIn("HOME", env)
            self.assertFalse((Path(directory) / "forbidden").exists())

    def test_process_credentials_take_precedence_and_missing_key_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("OPENAI_API_KEY=fixture-file-key\n")
            with patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-process-key"}, clear=True):
                self.assertEqual(config.environment(path)["OPENAI_API_KEY"], "fixture-process-key")
            path.write_text("OPENAI_API_KEY=\n")
            with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "OPENAI_API_KEY is missing"):
                config.environment(path)

class LiveCoverageTest(unittest.TestCase):
    def verify_status(self, status, features):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "docs").mkdir()
            (root / "Adapter.java").write_text("// A unit-test implementation fixture, not a verified model adapter.\n")
            shutil.copy2(ROOT / "scripts/update-coverage.py", root / "scripts/update-coverage.py")
            coverage = {"features": [{"id": "live-model", "implementation": "Adapter.java", "checks": []}]}
            (root / "docs/feature-coverage.json").write_text(json.dumps(coverage))
            (root / "docs/verification.json").write_text(json.dumps({"live": {"status": status, "featureIds": features}}))
            subprocess.run([sys.executable, str(root / "scripts/update-coverage.py")], check=True, capture_output=True)
            return json.loads((root / "docs/feature-coverage.json").read_text())["features"][0]

    def test_failed_or_unrun_live_attempt_cannot_verify_a_feature(self):
        for status in ("failed", "not_run"):
            with self.subTest(status=status):
                feature = self.verify_status(status, ["live-model"])
                self.assertEqual(feature["status"], "implemented")
                self.assertEqual(feature["liveVerification"], "not verified")

    def test_partial_run_grants_credit_only_for_observed_features(self):
        self.assertEqual(self.verify_status("partial", [])["status"], "implemented")
        self.assertEqual(self.verify_status("partial", ["live-model"])["liveVerification"], "verified")

if __name__ == "__main__":
    unittest.main()
