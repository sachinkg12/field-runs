import json
from pathlib import Path
import tempfile
import unittest

from model_endpoint import Budget


class BudgetTests(unittest.TestCase):
    def test_unknown_usage_blocks_every_later_request(self):
        with tempfile.TemporaryDirectory() as directory:
            budget = Budget(Path(directory) / 'journal.jsonl', 5)
            budget.reserve(b'{}', 'first')
            with self.assertRaisesRegex(RuntimeError, 'Unresolved'):
                Budget(budget.path, 5).reserve(b'{}', 'second')

    def test_spending_and_next_request_must_both_fit(self):
        with tempfile.TemporaryDirectory() as directory:
            budget = Budget(Path(directory) / 'journal.jsonl', '.06')
            identity, _ = budget.reserve(b'{}', 'first')
            budget.settle(identity, {'input_tokens': 10000, 'output_tokens': 1000})
            self.assertEqual(str(budget.totals()[0]), '0.03')
            with self.assertRaisesRegex(RuntimeError, 'allowance'):
                budget.reserve(b'{}', 'second')

    def test_unexpected_usage_is_not_silently_free(self):
        with tempfile.TemporaryDirectory() as directory:
            budget = Budget(Path(directory) / 'journal.jsonl', 5)
            identity, _ = budget.reserve(b'{}', 'first')
            with self.assertRaisesRegex(RuntimeError, 'Missing'):
                budget.settle(identity, {})
            self.assertTrue(budget.totals()[1])

    def test_larger_allowance_requires_a_changed_authorization(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError): Budget(Path(directory) / 'journal.jsonl', 100)


if __name__ == '__main__': unittest.main()
