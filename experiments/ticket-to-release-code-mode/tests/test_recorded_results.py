import hashlib
from pathlib import Path
import tempfile
import unittest
from recorded_results import safe_path, write_files


class PublishedRecordingPaths(unittest.TestCase):
    def test_parent_or_absolute_paths_are_rejected_before_writing(self):
        for name in ['../escape', '/tmp/escape', 'folder/../../escape', 'folder\\escape', '']:
            with self.subTest(name=name), self.assertRaises(ValueError): safe_path(name)

    def test_exact_recorded_text_bytes_are_preserved(self):
        text = '{\n  "usage": {"input_tokens": 123}\n}\n'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); write_files(root, {'001/response.json': text})
            self.assertEqual((root/'001/response.json').read_bytes(), text.encode())

    def test_nontext_record_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError): write_files(Path(temporary), {'response.json': 12})
