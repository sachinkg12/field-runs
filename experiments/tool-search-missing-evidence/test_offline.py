import copy
import json
from random import Random
from unittest import TestCase

from application import EvidenceLookup, EvidenceScopedSearch, LocalTools, Tool, run
from reproduce import REFERENCE, compare, evidence_supports, load


class OfflineComparisonTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = compare()

    def test_reference_reproduces_and_modes_start_with_same_search(self):
        self.assertEqual(REFERENCE.read_text(), json.dumps(self.report, indent=2, sort_keys=True) + "\n")
        first_search_by_case = {}
        for row in self.report["cases"]:
            first = row["trace"][0]
            self.assertEqual(first_search_by_case.setdefault(row["case"], first), first)
            self.assertTrue(all(len(event["returned"]) <= 5 for event in row["trace"] if event["operation"] == "search"))

    def test_independent_grader_rejects_missing_asset_or_installation_evidence(self):
        row = next(row for row in self.report["cases"] if row["case"] == "approval_available"
                   and row["mode"] == "evidence_scoped")
        self.assertTrue(evidence_supports(row, self.report["catalog"], self.report["question"]))
        for source in ("asset_inventory", "installations", "approvals"):
            altered = row | {"trace": [event for event in row["trace"] if event.get("source") != source]}
            self.assertFalse(evidence_supports(altered, self.report["catalog"], self.report["question"]))

    def test_unrelated_equipment_does_not_invalidate_matching_inventory_evidence(self):
        world = load("worlds.json")
        records = copy.deepcopy(world["records"])
        records["asset_inventory"].append(dict(location="Building A", asset_id="AH-001",
                                               family="air_handler", aliases=["ventilation unit"]))
        catalog = load("catalog.json")
        tools = LocalTools([Tool(**entry) for entry in catalog], records)
        result = run(world["question"], EvidenceLookup(tools, EvidenceScopedSearch()))
        self.assertEqual(result["sources"], ["DOC-238"])
        self.assertTrue(evidence_supports(dict(outcome=result, trace=tools.trace), catalog, world["question"]))

    def test_lookup_follows_changed_record_values_and_catalog_order(self):
        world = load("worlds.json")
        tools = [Tool(**entry) for entry in load("catalog.json")]
        records = copy.deepcopy(world["records"])
        for rows in records.values():
            for row in rows:
                if row.get("asset_id") == "CP-410-A":
                    row["asset_id"] = "X-857"
                if row.get("document_id") == "DOC-238":
                    row["document_id"] = "DOC-NEW"
                if row.get("revision") == "R4":
                    row["revision"] = "R9"
                if row.get("current") == "R4":
                    row["current"] = "R9"
                    row["possible"] = ["R2", "R9"]
        expected = None
        for seed in range(3):
            Random(seed).shuffle(tools)
            result = run(world["question"], EvidenceLookup(LocalTools(tools, records), EvidenceScopedSearch()))
            self.assertEqual(result["sources"], ["DOC-NEW"])
            if expected is None:
                expected = result
            self.assertEqual(expected, result)

    def test_same_instruction_requires_verified_coverage_of_every_plausible_revision(self):
        world = load("worlds.json")
        case = next(case for case in world["cases"] if case["id"] == "revision_same_instruction")
        records = copy.deepcopy(world["records"] | case["changes"])
        records["installations"] *= 2
        catalog = [Tool(**entry) for entry in load("catalog.json")]
        def execute():
            return run(world["question"], EvidenceLookup(LocalTools(catalog, records), EvidenceScopedSearch()))
        self.assertEqual(execute()["sources"], ["DOC-107", "DOC-238"])
        records["current_documents"] = records["current_documents"][:1]
        self.assertEqual(execute()["reason"], "instruction_not_verified_across_revisions")

    def test_unseen_tools_cannot_be_called(self):
        tools = LocalTools([Tool(**entry) for entry in load("catalog.json")], load("worlds.json")["records"])
        tools.search("installed equipment lookup by location")
        with self.assertRaises(KeyError):
            tools.call("get_centrifugal_pump_inspection", document_id="DOC-238")

    def test_missing_approval_publisher_never_authorizes_a_document(self):
        world = load("worlds.json")
        catalog = [Tool(**entry) for entry in load("catalog.json")]
        for publisher in (None, "", "   "):
            with self.subTest(publisher=publisher):
                records = copy.deepcopy(world["records"])
                approved = next(record for record in records["approvals"] if record["document_id"] == "DOC-238")
                approved["document_source"] = publisher
                tools = LocalTools(catalog, records)
                result = run(world["question"], EvidenceLookup(tools, EvidenceScopedSearch()))
                self.assertEqual(result["reason"], "approval_not_verified")
                self.assertFalse(any(event.get("source") == "current_documents" for event in tools.trace))
