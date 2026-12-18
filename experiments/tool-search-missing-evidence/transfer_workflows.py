"""Two read-only workflows using local snapshots and the common tool search."""

import re


QUERIES = {
    "cluster": "Kubernetes cluster inventory and control plane membership",
    "api_server_versions": "Kubernetes cluster component version inventory",
    "kubelet_policy": "Kubernetes kubelet version compatibility policy",
    "pull": "GitHub pull request details",
    "changed_files": "GitHub pull request list changed files",
    "codeowners": "GitHub search repository ownership file CODEOWNERS",
}
KUBERNETES_POLICY = "https://kubernetes.io/releases/version-skew-policy/"
OWNER_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def decision(status, reason, value=None, evidence=()):
    return dict(status=status, reason=reason, value=value, evidence=list(evidence))


def one(rows):
    """Allow repeated copies of one record, and leave conflicts unresolved."""
    return rows[0] if rows and all(row == rows[0] for row in rows) else None


def kubelet_question(question):
    match = re.fullmatch(r"Does Kubernetes support kubelet (1\.\d+) on cluster ([a-z][\w-]*)\?", question)
    if not match:
        raise ValueError("Expected a Kubernetes kubelet compatibility question")
    return int(match[1].split(".")[1]), match[2]


def minor(version):
    match = re.fullmatch(r"1\.(\d+)(?:\.\d+)?", version) if isinstance(version, str) else None
    return int(match[1]) if match else None


def kubelet_compatibility(question, lookup):
    requested, cluster = kubelet_question(question)
    inventories, _ = lookup.read("cluster", family="kubernetes", allowed_source="cluster_inventory", cluster=cluster,
                                 refinement=f"kubernetes cluster membership {cluster}")
    roster = one(inventories)
    members = roster.get("members") if roster else None
    if (not roster or not roster.get("snapshot") or roster.get("complete") is not True
            or not isinstance(members, list) or not members
            or any(not isinstance(member, str) or not member.strip() for member in members)):
        return decision("defer", "control_plane_members_unverified")

    live, reached = lookup.read(
        "api_server_versions", family="kubernetes", allowed_source="api_server_snapshots",
        cluster=cluster, snapshot=roster["snapshot"], refinement="kubernetes api server replica versions",
    )
    if not reached:
        return decision("defer", "version_tool_unavailable")
    expected = set(members)
    if {row.get("member") for row in live} != expected:
        return decision("defer", "control_plane_versions_incomplete")
    if any(minor(row.get("version")) is None for row in live):
        return decision("defer", "unsupported_version_format")
    observed = {member: {row["version"] for row in live if row["member"] == member} for member in expected}
    if any(len(versions) != 1 for versions in observed.values()):
        return decision("defer", "conflicting_api_server_versions")
    versions = {member: minor(next(iter(observed[member]))) for member in sorted(expected)}

    policies, _ = lookup.read(
        "kubelet_policy", family="kubernetes", allowed_source="upstream_kubernetes_policy",
        rule="kubelet", refinement="kubernetes upstream kubelet version skew",
    )
    policy = one(policies)
    numeric_fields = ("min_minor", "max_kubelet_lag", "max_control_plane_skew")
    if (not policy or policy.get("url") != KUBERNETES_POLICY
            or any(type(policy.get(field)) is not int or policy[field] < 0 for field in numeric_fields)):
        return decision("defer", "upstream_policy_unverified")
    oldest = min(versions.values())
    newest = max(versions.values())
    if min(oldest, requested) < policy["min_minor"]:
        return decision("defer", "outside_captured_policy_range")
    if newest - oldest > policy["max_control_plane_skew"]:
        return decision("defer", "outside_control_plane_skew_limit")
    lower = max(policy["min_minor"], newest - policy["max_kubelet_lag"])
    return decision(
        "answer", "upstream_version_skew_checked",
        dict(supported=lower <= requested <= oldest, api_servers=versions, supported_min=lower, supported_max=oldest),
        (roster["snapshot"], policy["url"]),
    )


def ownership_question(question):
    match = re.fullmatch(r"Who owns the changed files in ([\w.-]+/[\w.-]+) pull request #(\d+)\?", question)
    if not match:
        raise ValueError("Expected a GitHub pull request ownership question")
    return match[1], int(match[2])


def parse_owner_rules(content):
    """Parse fixture syntax: a global rule, or rooted file and directory rules."""
    rules = []
    for line in content.splitlines():
        parts = line.split("#", 1)[0].split()
        if not parts:
            continue
        pattern, *owners = parts
        simple_path = re.fullmatch(r"/[\w./-]+", pattern)
        if pattern != "*" and (not simple_path or ".." in pattern.strip("/").split("/")):
            raise ValueError("Pattern outside this fixture's CODEOWNERS subset")
        if any(not re.fullmatch(r"@[\w-]+(?:/[\w-]+)?", owner) for owner in owners):
            raise ValueError("Owner outside this fixture's CODEOWNERS subset")
        rules.append((pattern, owners))
    return rules


def owners_for(path, rules):
    owners = []
    rooted = "/" + path
    for pattern, rule_owners in rules:
        if (pattern == "*" or pattern == rooted
                or (pattern.endswith("/") and rooted.startswith(pattern))):
            owners = rule_owners
    return owners


def repository_path(path):
    return (isinstance(path, str) and "\0" not in path
            and all(part not in {"", ".", ".."} for part in path.split("/")))


def pull_request_owners(question, lookup):
    repository, number = ownership_question(question)
    identity = dict(repo=repository, number=number)
    pulls, _ = lookup.read("pull", family="github", allowed_source="pull_requests",
                           refinement=f"github pull request metadata {repository} {number}", **identity)
    pull = one(pulls)
    if (not pull or any(not isinstance(pull.get(field), str) or not pull[field].strip()
                        for field in ("base_commit", "head_commit", "base_ref", "base_repo"))
            or type(pull.get("changed_files")) is not int or pull["changed_files"] < 0):
        return decision("defer", "pull_snapshot_unverified")

    files, reached = lookup.read("changed_files", family="github", allowed_source="pull_files",
                                  head_commit=pull["head_commit"], base_commit=pull["base_commit"],
                                  refinement="github pull request changed file paths", **identity)
    if not reached:
        return decision("defer", "changed_files_tool_unavailable")
    if any(not repository_path(row.get("path")) for row in files):
        return decision("defer", "changed_files_incomplete")
    paths = sorted({row["path"] for row in files})
    if len(paths) != pull["changed_files"]:
        return decision("defer", "changed_files_incomplete")
    if not paths:
        return decision("answer", "no_changed_files", {}, (pull["base_commit"], pull["head_commit"]))

    files, reached = lookup.read("codeowners", family="github", allowed_source="repository_snapshots",
                                  repo=pull["base_repo"], commit=pull["base_commit"],
                                  refinement=f"github codeowners {pull['base_ref']} repository file")
    if not reached:
        return decision("defer", "codeowners_tool_unavailable")
    for location in OWNER_PATHS:
        records = [row for row in files if row.get("path") == location]
        record = one(records)
        if not record or record.get("status") not in {"found", "absent"}:
            return decision("defer", "base_branch_ownership_unverified")
        if record["status"] == "absent":
            continue
        if not isinstance(record.get("text"), str):
            return decision("defer", "base_branch_ownership_unverified")
        try:
            rules = parse_owner_rules(record["text"])
        except ValueError:
            return decision("defer", "codeowners_syntax_not_supported")
        return decision("answer", "base_branch_codeowners_checked",
                        {path: owners_for(path, rules) for path in paths},
                        (pull["base_commit"], pull["head_commit"], location))
    return decision("answer", "no_codeowners_in_base_snapshot", {path: [] for path in paths},
                    (pull["base_commit"], pull["head_commit"]))
