"""Read-only operations over fictional records, keyed by project and record ID."""

from copy import deepcopy
import json
from pathlib import Path

DATA = json.loads((Path(__file__).parent / "fixtures/backend.json").read_text())


def project_data(project):
    if project not in DATA:
        raise ValueError("Unknown project")
    return DATA[project]


def find(records, identifier, field="id"):
    for record in records:
        if record[field] == identifier:
            return record
    raise ValueError("Unknown record")


def run(project, record_id):
    return find(project_data(project)["runs"], record_id)


def release(project, record_id):
    records = project_data(project)["releases"]
    return next((r for r in records if r["id"] == record_id or r["version"] == record_id), None) or find(records, record_id)


def docs(project):
    return project_data(project)["documentation"]


def page(project, record_id):
    return find(docs(project)["pages"], record_id)


def select(record, fields):
    return {key: deepcopy(record[key]) for key in fields}


def build_find_runs(project, record_id, detail):
    return [select(r, ("id", "branch", "commit", "status")) for r in project_data(project)["runs"] if not detail or detail in (r["branch"], r["commit"])]


def build_get_run(project, record_id, detail):
    return select(run(project, record_id), ("id", "branch", "commit", "status"))


def build_list_steps(project, record_id, detail):
    return deepcopy(run(project, record_id)["steps"])


def build_get_step_log(project, record_id, detail):
    logs = run(project, record_id)["logs"]
    if detail not in logs:
        raise ValueError("Unknown step log")
    return {"step_id": detail, "text": logs[detail], "complete": True}


def build_list_artifacts(project, record_id, detail):
    return [select(a, ("id", "name", "media_type", "size_bytes")) for a in run(project, record_id)["artifacts"]]


def build_get_artifact(project, record_id, detail):
    return deepcopy(find(run(project, record_id)["artifacts"], detail))


def release_find_versions(project, record_id, detail):
    return [select(r, ("id", "version", "commit", "state")) for r in project_data(project)["releases"] if r["version"].startswith(detail)]


def release_get_version(project, record_id, detail):
    return select(release(project, record_id), ("id", "version", "commit", "state"))


def release_list_deployments(project, record_id, detail):
    return [deepcopy(d) for d in release(project, record_id)["deployments"] if not detail or d["environment"] == detail]


def release_get_deployment(project, record_id, detail):
    records = [d for r in project_data(project)["releases"] for d in r["deployments"]]
    return deepcopy(find(records, record_id))


def release_get_notes(project, record_id, detail):
    return deepcopy(release(project, record_id)["notes"])


def release_get_checks(project, record_id, detail):
    return deepcopy(release(project, record_id)["checks"])


def docs_search_pages(project, record_id, detail):
    return [select(p, ("id", "title", "version", "text")) for p in docs(project)["pages"] if (not record_id or p["version"] == record_id) and detail.lower() in (p["title"] + " " + p["text"]).lower()]


def docs_get_page(project, record_id, detail):
    return select(page(project, record_id), ("id", "title", "version", "text"))


def docs_list_sections(project, record_id, detail):
    return deepcopy(page(project, record_id)["sections"])


def docs_lookup_symbol(project, record_id, detail):
    values = docs(project)["symbols"]
    if detail not in values:
        raise ValueError("Unknown symbol")
    return deepcopy(values[detail])


def docs_get_example(project, record_id, detail):
    values = docs(project)["examples"]
    if record_id not in values:
        raise ValueError("Unknown example")
    return deepcopy(values[record_id])


def docs_list_versions(project, record_id, detail):
    return deepcopy(docs(project)["versions"])


OPERATIONS = {fn.__name__: fn for fn in (
    build_find_runs, build_get_run, build_list_steps, build_get_step_log,
    build_list_artifacts, build_get_artifact, release_find_versions,
    release_get_version, release_list_deployments, release_get_deployment,
    release_get_notes, release_get_checks, docs_search_pages, docs_get_page,
    docs_list_sections, docs_lookup_symbol, docs_get_example, docs_list_versions,
)}


def execute(name, project, record_id="", detail=""):
    if name not in OPERATIONS:
        raise ValueError("Unknown operation")
    data = OPERATIONS[name](project, record_id, detail)
    return {"server": name.split("_", 1)[0], "tool": name, "project": project,
            "record_id": record_id, "detail": detail, "data": data}
