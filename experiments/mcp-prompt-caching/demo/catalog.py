"""Descriptions of the implemented fictional developer tools."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Definition:
    name: str
    description: str


CATALOGS = {
    'build': [
        Definition('build_find_runs', 'Find build runs in a project. The optional detail value filters by an exact branch or commit. Return each matching run ID, branch, commit and status. Use build_get_run for one known run or build_list_steps for its steps.'),
        Definition('build_get_run', 'Read one build run by project and record_id. Return its ID, branch, commit and overall status. Use build_list_steps for individual steps and build_get_step_log for a selected step log.'),
        Definition('build_list_steps', 'List the ordered steps for a build run. Supply project and the run ID in record_id. Return every step ID, name and status, including skipped steps. Use build_get_step_log to read the text from a selected step.'),
        Definition('build_get_step_log', 'Read one build step log. Supply project, the run ID in record_id and the step ID in detail. Return step_id, log text and a complete flag. An unknown project, run or log returns an error.'),
        Definition('build_list_artifacts', 'List artifact metadata for a build run. Supply project and the run ID in record_id. Return artifact IDs, names, media types and sizes in bytes. Use build_get_artifact for a text preview. A run without artifacts returns an empty list.'),
        Definition('build_get_artifact', 'Read one build artifact and its text preview. Supply project, the run ID in record_id and the artifact ID in detail. Return artifact metadata and preview. Unknown identifiers return an error.'),
    ],
    'release': [
        Definition('release_find_versions', 'Find releases for a project. The optional detail value filters by version prefix. Return the ID, version, source commit and state for each matching release. Use release_get_version for one exact version.'),
        Definition('release_get_version', 'Read one release by project and its ID or exact version in record_id. Return release ID, version, source commit and state. Release notes and recorded checks are available through release_get_notes and release_get_checks.'),
        Definition('release_list_deployments', 'List deployments for a release. Supply project and the release ID or exact version in record_id. Optional detail filters by environment. Return deployment ID, environment, version, status and failure reason.'),
        Definition('release_get_deployment', 'Read one deployment by project and its deployment ID in record_id. Return ID, environment, release_version, status and failure_reason. A failed rollout is distinct from a live deployment. Use release_list_deployments when only the release is known.'),
        Definition('release_get_notes', 'Read release notes by project and release ID or exact version in record_id. Return the recorded new features, fixes and limitations. This reads the release notes and does not change a deployment.'),
        Definition('release_get_checks', 'Read recorded prepublication checks for a release. Supply project and release ID or exact version in record_id. Return check names and outcomes. These results describe the recorded release checks.'),
    ],
    'docs': [
        Definition('docs_search_pages', 'Search project documentation. Supply search text in detail, and optionally a documentation version in record_id. Return matching page IDs, titles, versions and text. Use docs_get_page when the page ID is already known.'),
        Definition('docs_get_page', 'Read a documentation page by project and page ID in record_id. Return the page ID, title, documented version and complete text. The same page ID can contain different text in different projects. Use docs_list_sections for its headings.'),
        Definition('docs_list_sections', 'List the sections of a documentation page. Supply project and page ID in record_id. Return section IDs, headings and heading levels in document order. Unknown page IDs return an error.'),
        Definition('docs_lookup_symbol', 'Look up a documented API symbol. Supply project and the qualified symbol name in detail. Return its signature, documented version and description. This reads documentation rather than inspecting an installed package.'),
        Definition('docs_get_example', 'Read one documentation code example. Supply project and example ID in record_id. Return the language, required package versions and code text. This tool returns the example without executing it.'),
        Definition('docs_list_versions', 'List the available documentation version labels for a project. Return the recorded version labels in their stored order. Use a returned version to restrict docs_search_pages when searching older documentation.'),
    ],
}


def definitions(domain):
    return sorted(CATALOGS[domain], key=lambda item: item.name)
