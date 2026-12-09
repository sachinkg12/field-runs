#!/usr/bin/env python3
"""Derive verification status from actual JUnit reports; never mark a missing check passed."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
path = ROOT / "docs/feature-coverage.json"
coverage = json.loads(path.read_text())
evidence_path = ROOT / "docs/verification.json"
evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else {}
live = evidence.get("live", {})
live_features = set(live.get("featureIds", [])) if live.get("status") in ("passed", "partial") else set()
live_evidence = {feature:"docs/verification.json#live" for feature in live_features}
for section in ("liveIdeas","liveMcpFull","liveReviewers","freshMcpUiDemo","claimPreservationMcpLive"):
    observed = evidence.get(section, {})
    if observed.get("status") == "passed":
        for feature in observed.get("featureIds", []):
            live_features.add(feature)
            live_evidence[feature] = "docs/verification.json#" + section
cases = []
for report in ROOT.glob("*/target/surefire-reports/TEST-*.xml"):
    for case in ET.parse(report).getroot().iter("testcase"):
        cases.append({"class": case.get("classname", ""), "name": case.get("name", ""),
                      "passed": case.find("failure") is None and case.find("error") is None and case.find("skipped") is None})

for feature in coverage["features"]:
    checks = feature.get("checks", [])
    verified = bool(checks)
    for check in checks:
        class_name, method = check.split("#", 1)
        matching = [c for c in cases if c["class"] == class_name and c["name"].startswith(method)]
        verified = verified and bool(matching) and all(c["passed"] for c in matching)
    implemented = (ROOT / feature["implementation"].split("#", 1)[0]).is_file()
    feature["status"] = "verified" if implemented and (verified or feature["id"] in live_features) else "implemented" if implemented else "pending"
    feature["liveVerification"] = "verified" if feature["id"] in live_features else "not verified"
    if feature["id"] in live_features:
        feature["liveEvidence"] = live_evidence[feature["id"]]
    else:
        feature.pop("liveEvidence", None)
    if feature["id"] == "live-model":
        feature["verification"] = feature.get("liveEvidence", "")
        feature["notes"] = ("Live provider completed the recorded application workflow. Consult the live checks for stages exercised and remaining gaps."
            if "live-model" in live_features else "Compiled integration. No successful live application workflow is recorded.")

coverage["liveProvider"] = (
    "Verified with " + live.get("configuredModel", "configured model") + "; workflow " + live.get("status", "unknown")
    if "live-model" in live_features else
    "Not verified: API credentials are not configured" if live.get("reason") == "missing_credentials" else
    "Not verified: live workflow failed" if live.get("status") == "failed" else "Not verified"
)

if evidence.get("liveMcpFull"):
    latest = evidence["liveMcpFull"]
    if latest.get("status")=="passed":
        coverage["liveProvider"]="Verified with "+latest.get("model",latest.get("configuredModel","configured model"))+"; latest full MCP flow passed"
    else:
        coverage["liveProvider"] += "; latest full MCP flow " + latest.get("status","unknown")

if evidence.get("freshMcpUiDemo"):
    fresh=evidence["freshMcpUiDemo"]
    coverage["liveProvider"]="Tested with "+fresh.get("model","configured model")+"; fresh UI flow "+fresh.get("status","unknown")+" ("+fresh.get("flowStatus","unknown")+")"

if evidence.get("claimPreservationMcpLive"):
    latest=evidence["claimPreservationMcpLive"]
    coverage["liveProvider"]="Tested with "+latest.get("model","configured model")+"; claim preservation flow "+latest.get("status","unknown")+" ("+latest.get("flowStatus","unknown")+")"

coverage["verificationSummary"] = {"jvmTests": len(cases), "passed": sum(c["passed"] for c in cases),
    "failedOrSkipped": sum(not c["passed"] for c in cases), "generatedAt": datetime.now(timezone.utc).isoformat()}
flow_key = next((key for key in ("claimPreservationMcpLive","freshMcpUiDemo","liveMcpFull","liveContinuation") if evidence.get(key)), "liveContinuation")
continuation = evidence.get(flow_key, {})
coverage["humanReviewFlow"] = {
    "status": continuation.get("status", "not_run"),
    "evidence": "docs/verification.json#" + flow_key,
    "checks": continuation.get("checks", {}),
    "runs": continuation.get("runs", []),
    "note": "Application flow evidence, not additional Spring product features or a factual-accuracy evaluation."
}
path.write_text(json.dumps(coverage, indent=2) + "\n")
counts = {s: sum(f["status"] == s for f in coverage["features"]) for s in ("verified", "implemented", "pending")}
print(json.dumps({"coverage": counts, "verification": coverage["verificationSummary"]}, indent=2))
