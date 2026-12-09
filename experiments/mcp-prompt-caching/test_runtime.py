"""Check the explicit per-run allowance without making provider requests."""
import json
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from paid_proxy import StudyServer


class RunAllowanceTest(unittest.TestCase):
    def test_run_allowance_counts_only_its_retained_ledger(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)
            server=object.__new__(StudyServer)
            server.directory=directory
            server.config={'budget_scope':'run'}
            self.assertEqual(server.spent(),Decimal('0'))
            ledger=directory/'provider-ledger.jsonl'
            ledger.write_text(json.dumps({'estimated_usd':'1.25'})+'\n'+json.dumps({'estimated_usd':'0.30'})+'\n')
            self.assertEqual(server.spent(),Decimal('1.55'))
            self.assertEqual(len(ledger.read_text().splitlines()),2)


if __name__=='__main__':unittest.main()
