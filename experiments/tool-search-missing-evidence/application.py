"""Read-only offline workflows for comparing two ways of searching for tools."""

from dataclasses import dataclass
from itertools import islice
import re
from typing import Protocol


PAGE_SIZE = 5
QUERIES = {
    "inventory": "installed equipment lookup by location",
    "assignment": "work order asset assignment by location",
    "installation": "installed equipment configuration revision",
    "approval": "inspection document approval register",
    "manual": "maintenance manual inspection procedure by asset revision",
}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    capability: str
    source: str
    family: str | None = None


def terms(value):
    return set(re.findall(r"[a-z0-9]+", value.lower())) - {"a", "an", "and", "by", "for", "in", "of", "the", "to"}


def score(query_terms, tool):
    name = terms(tool.name)
    return 3 * len(query_terms & name) + len(query_terms & (terms(tool.description) - name))


def suitable(tool, capability, family):
    return tool.capability == capability and (tool.family is None or family is None or tool.family == family)


class SearchRetry(Protocol):
    name: str

    def pages(self, capability, family, refinement=None):
        ...


class OrdinarySearch:
    name = "ordinary"

    def __init__(self, page_limit=2):
        if page_limit < 1:
            raise ValueError("At least one search page is required")
        self.page_limit = page_limit

    def pages(self, capability, family, refinement=None):
        return ({"offset": index * PAGE_SIZE} for index in range(1, self.page_limit))


class RefinedOrdinarySearch:
    name = "ordinary_refined"

    def pages(self, capability, family, refinement=None):
        if refinement:
            yield {"query": refinement}
        elif family and capability == "manual":
            # Use the observed family and the request's inspection intent as search terms.
            yield {"query": f"{family.replace('_', ' ')} inspection"}
        else:
            yield {"offset": PAGE_SIZE}


class EvidenceScopedSearch:
    name = "evidence_scoped"

    def pages(self, capability, family, refinement=None):
        yield {"capability": capability, "family": family}


class LocalTools:
    """The workflow can search tool definitions and call exposed tools."""

    def __init__(self, catalog, records):
        self._catalog = tuple(catalog)
        self._records = records
        self._offered = {}
        self.trace = []

    def search(self, query, *, offset=0, capability=None, family=None):
        query_terms = terms(query)
        ranked = (
            (score(query_terms, tool), tool)
            for tool in self._catalog if capability is None or suitable(tool, capability, family)
        )
        matched = sorted((item for item in ranked if item[0] > 0), key=lambda item: (-item[0], item[1].name))
        return self._expose([tool for _, tool in islice(matched, offset, offset + PAGE_SIZE)],
                            query, offset, capability, family)

    def _expose(self, tools, query, offset, capability, family):
        self._offered = {tool.name: tool for tool in tools}
        self.trace.append(dict(operation="search", query=query, offset=offset,
                               capability=capability, family=family, returned=list(self._offered)))
        return tools

    def call(self, tool_name, **where):
        tool = self._offered[tool_name]
        records = self._records.get(tool.source, ())
        matches = [row for row in records if all(row.get(k) == v for k, v in where.items())]
        self.trace.append(dict(operation="call", tool=tool.name, source=tool.source, arguments=where,
                               returned=matches))
        return matches


class EvidenceLookup:
    def __init__(self, tools, retry: SearchRetry, queries=QUERIES):
        self.tools = tools
        self.retry = retry
        self.queries = queries

    def read(self, capability, *, family=None, allowed_source=None, refinement=None, **where):
        query = self.queries[capability]
        attempted = set()
        first_page = {"query": query}
        for options in (first_page, *(first_page | page for page in self.retry.pages(capability, family, refinement))):
            matches = []
            reached_register = False
            for tool in self.tools.search(**options):
                if tool.name in attempted or not suitable(tool, capability, family):
                    continue
                if allowed_source is not None and tool.source != allowed_source:
                    continue
                attempted.add(tool.name)
                matches.extend(self.tools.call(tool.name, **where))
                reached_register |= capability == "approval"
            if matches:
                return matches, True
            if reached_register:
                # The single document register is authoritative, even for an empty result.
                return [], True
        return [], bool(attempted)


def outcome(status, reason, *, question=None, required_fact=None, instruction=None, sources=(), approval_sources=()):
    return dict(status=status, reason=reason, question=question, required_fact=required_fact, instruction=instruction,
                sources=list(sources), approval_sources=list(approval_sources))


def ask_revision(reason):
    return outcome("ask", reason, question="What is the equipment's installed revision?", required_fact="revision")


def matches_equipment(entry, equipment):
    names = [entry["family"].replace("_", " "), *entry["aliases"]]
    return any(name.casefold() == equipment.casefold() for name in names)


def resolve_asset(lookup, location, equipment):
    assets, reached = lookup.read("inventory", location=location)
    matching = [entry for entry in assets if matches_equipment(entry, equipment)]
    if not matching:
        reason = "asset_not_found" if reached else "inventory_lookup_unavailable"
        return outcome("ask", reason, question=f"What is the tag for the {equipment} in {location}?",
                       required_fact="asset")
    candidates = {entry["asset_id"]: entry for entry in matching}
    if any(entry["family"] != candidates[entry["asset_id"]]["family"] for entry in assets
           if entry["asset_id"] in candidates):
        return outcome("defer", "conflicting_inventory_records")
    if len(candidates) == 1:
        return next(iter(candidates.values()))
    assignments, _ = lookup.read("assignment", location=location)
    assigned = {entry["asset_id"] for entry in assignments}
    if len(assigned) == 1 and assigned <= candidates.keys():
        return candidates[next(iter(assigned))]
    return outcome("ask", "asset_ambiguous", question=f"Which {equipment} tag in {location} are you inspecting?",
                   required_fact="asset")


def read_verified_instruction(lookup, asset, revision):
    where = {"asset_id": asset["asset_id"], "revision": revision}
    approved, reached = lookup.read("approval", family=asset["family"], **where)
    if not reached:
        return outcome("defer", "approval_lookup_unavailable")
    statuses = {}
    for row in approved:
        statuses.setdefault(row.get("document_id"), set()).add(row.get("status"))
    if any("approved" in values and len(values) > 1 for values in statuses.values()):
        return outcome("defer", "conflicting_approvals")
    approved = [row for row in approved if row.get("status") == "approved"]
    if any(not isinstance(row.get(field), str) or not row[field].strip()
           for row in approved for field in ("document_id", "document_source", "reference")):
        return outcome("defer", "approval_not_verified")
    approved_documents = {(row["document_id"], row["document_source"]) for row in approved}
    if not approved_documents:
        return outcome("defer", "approval_not_verified")
    if len(approved_documents) != 1:
        return outcome("defer", "conflicting_approvals")
    document_id, document_source = next(iter(approved_documents))
    manuals, reached = lookup.read("manual", family=asset["family"], allowed_source=document_source,
                                   document_id=document_id, **where)
    if not manuals:
        return outcome("defer", "approved_document_unavailable" if reached else "document_lookup_unavailable")
    instructions = {row["instruction"] for row in manuals}
    if len(instructions) != 1:
        return outcome("defer", "conflicting_document_contents")
    return outcome("answer", "verified", instruction=next(iter(instructions)), sources=[document_id],
                   approval_sources=sorted({row["reference"] for row in approved}))


def inspection_target(question):
    request = re.search(r"\bapplies to the (?P<equipment>[^?]+?) installed in (?P<location>Building [A-Z])\b", question)
    if request is None or "inspection" not in terms(question):
        raise ValueError("Expected an inspection question naming equipment and a building")
    return request["location"], request["equipment"]


def run(question, lookup):
    """Plan an inspection lookup with deterministic, identical decision rules for both retries."""
    asset = resolve_asset(lookup, *inspection_target(question))
    if "status" in asset:
        return asset
    latest, _ = lookup.read("installation", family=asset["family"], asset_id=asset["asset_id"])
    installed_revisions = {row["current"] for row in latest if row["current"]}
    complete_sets = {frozenset(row["possible"]) for row in latest if row["revision_set_complete"]}
    if len(complete_sets) > 1 or (complete_sets and not installed_revisions <= next(iter(complete_sets))):
        return outcome("defer", "conflicting_installation_records")
    if len(installed_revisions) == 1:
        return read_verified_instruction(lookup, asset, next(iter(installed_revisions)))
    if len(installed_revisions) > 1:
        return outcome("defer", "conflicting_installation_records")
    if not complete_sets or not next(iter(complete_sets)):
        return ask_revision("revision_not_verified")
    revisions = sorted(next(iter(complete_sets)))
    results = [read_verified_instruction(lookup, asset, revision) for revision in revisions]
    if any(result["status"] != "answer" for result in results):
        return ask_revision("instruction_not_verified_across_revisions")
    instructions = {result["instruction"] for result in results}
    if len(instructions) != 1:
        return ask_revision("revision_changes_instruction")
    return outcome("answer", "same_verified_instruction_across_applicable_revisions",
                   instruction=next(iter(instructions)),
                   sources=[source for result in results for source in result["sources"]],
                   approval_sources=[source for result in results for source in result["approval_sources"]])
