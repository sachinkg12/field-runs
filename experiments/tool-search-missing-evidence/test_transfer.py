from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

from application import Tool
from reproduce import load
from transfer import BudgetedTools, REFERENCE, RETRIES, SEARCH_LIMIT, TOOL_CALL_LIMIT, compare, execute, grade, run_cases


class TransferTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = compare()
        cls.catalog = [Tool(**entry) for entry in load("transfer-catalog.json")]
        cls.key = load("transfer-answer-key.json")

    def row(self, case):
        return next(row for row in self.report["cases"] if row["case"] == case and row["mode"] == "evidence_scoped")

    def test_reference_reproduces_and_pairs_have_same_initial_search_and_limits(self):
        self.assertEqual(REFERENCE.read_text(), json.dumps(self.report, indent=2, sort_keys=True) + "\n")
        pairs = {}
        for row in self.report["cases"]:
            query = (row["question"], row["trace"][0])
            self.assertEqual(pairs.setdefault(row["case"], query), query)
            searches = [event for event in row["trace"] if event["operation"] == "search"]
            calls = [event for event in row["trace"] if event["operation"] == "call"]
            self.assertLessEqual(len(searches), SEARCH_LIMIT)
            self.assertLessEqual(len(calls), TOOL_CALL_LIMIT)
            self.assertTrue(all(len(event["returned"]) <= 5 for event in searches))

    def test_execution_never_opens_answer_key(self):
        def run_input_only(filename):
            if filename not in {"transfer-catalog.json", "transfer-worlds.json"}:
                self.fail(f"Unexpected input read before grading: {filename}")
            return load(filename)
        with patch("transfer.load", side_effect=run_input_only):
            cases, _ = run_cases()
        self.assertEqual(len(cases), len(self.report["cases"]))

    def test_grading_rejects_wrong_snapshot_and_missing_trace(self):
        row = deepcopy(self.row("split_control_plane"))
        version_read = next(event for event in row["trace"] if event.get("source") == "api_server_snapshots")
        version_read["returned"][0]["snapshot"] = "a-different-snapshot"
        self.assertEqual(grade(row, self.key[row["case"]], self.catalog), "incorrect_or_unsupported_answer")
        row = self.row("partial_replica_snapshot") | {"trace": []}
        self.assertEqual(grade(row, self.key[row["case"]], self.catalog), "unresolved")

    def test_changed_base_commit_cannot_use_owners_from_previous_commit(self):
        world = next(world for world in load("transfer-worlds.json") if world["workflow"] == "github")
        records = deepcopy(world["records"])
        records["pull_requests"][0]["base_commit"] = "new-release-base"
        for path in records["pull_files"]:
            path["base_commit"] = "new-release-base"
        for mode, retry in RETRIES.items():
            with self.subTest(mode=mode):
                result = execute("github", world["question"], BudgetedTools(self.catalog, records), retry)
                self.assertEqual(result["reason"], "base_branch_ownership_unverified")

    def test_malformed_changed_path_is_not_a_valid_diff(self):
        world = next(world for world in load("transfer-worlds.json") if world["workflow"] == "github")
        records = deepcopy(world["records"])
        records["pull_files"][0]["path"] = "../untrusted"
        result = execute("github", world["question"], BudgetedTools(self.catalog, records), RETRIES["evidence_scoped"])
        self.assertEqual(result["reason"], "changed_files_incomplete")

    def test_malformed_version_and_policy_do_not_produce_a_supported_answer(self):
        world = next(world for world in load("transfer-worlds.json") if world["workflow"] == "kubernetes")
        records = deepcopy(world["records"])
        records["api_server_snapshots"][0]["version"] = 38
        result = execute("kubernetes", world["question"], BudgetedTools(self.catalog, records), RETRIES["ordinary_refined"])
        self.assertEqual(result["reason"], "unsupported_version_format")
        records = deepcopy(world["records"])
        records["upstream_kubernetes_policy"][0]["max_kubelet_lag"] = "three"
        result = execute("kubernetes", world["question"], BudgetedTools(self.catalog, records), RETRIES["evidence_scoped"])
        self.assertEqual(result["reason"], "upstream_policy_unverified")
