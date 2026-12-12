"""Composition of task tools. Shared dispatch is independent of this catalog."""
from pathlib import Path
import json

from .core import (Tool, Context, Rejected, ReleasePolicy, schema, STRING, COMMIT,
                   file_target, service_target, sha)

ROOT = Path(__file__).resolve().parents[1]
TICKET = json.loads((ROOT / 'fixtures/ticket.json').read_text())
PATHS = ('service/search.py', 'clients/python_client.py', 'clients/java/DocumentClient.java')
REQUIRED = ('document-search', 'python-client', 'java-client')


def inventory():
    records = [
        ('document-search', [], ['service/search.py']),
        ('python-client', ['document-search'], ['clients/python_client.py']),
        ('java-client', ['document-search'], ['clients/java/DocumentClient.java']),
    ]
    records += [(name, ['document-search'], []) for name in [
        'indexer', 'portal', 'exporter', 'preview', 'archive', 'analytics',
        'notifier', 'ingestion', 'catalog',
    ]]
    return {name: {'id': name, 'dependencies': deps, 'change_paths': paths,
                   'windows': ['02:00-03:00 UTC'],
                   'evidence_kind': 'candidate-code' if paths else 'fixture-metadata'}
            for name, deps, paths in records}


def claim(c, a):
    if a['assignee'] != TICKET['assignee']:
        raise Rejected('Ticket is assigned to coding-agent')
    c.state['claimed'] = True
    return {'ticket': TICKET['id'], 'assignee': a['assignee']}


def create_branch(c, a):
    if a['branch'] != c.branch_name:
        raise Rejected('Only the assigned task branch is allowed')
    result = c.repository.branch(a['branch'])
    c.state['branched'] = True
    return result


def list_services(c, a):
    values = list(c.services)
    offset, size = a.get('cursor', 0), a.get('page_size', 4)
    if offset > len(values):
        raise Rejected('Invalid service cursor')
    end = min(offset + size, len(values))
    return {'items': [{'id': s} for s in values[offset:end]],
            'next_cursor': end if end < len(values) else None}


def read_file(c, a):
    content = c.repository.read(a['path'])
    return {'path': a['path'], 'content': content, 'sha256': sha(content)}


def write_file(c, a):
    result = c.repository.write(a['path'], a['content'], a['expected_sha256'])
    if result['changed']:
        c.state.update(verification=None, pushed_commit=None, approvals={}, plan=None)
    return {'path': a['path'], 'tree_digest': c.repository.digest(), **result}


def verify(c, a):
    digest = c.repository.digest()
    if a['tree_digest'] != digest:
        raise Rejected('Tree changed before verification')
    # A new observation supersedes the saved decision, including a failing recheck.
    c.state['plan'] = None
    c.state['verification'] = None
    results = [v.verify(c.repository) for v in c.verifiers]
    covered = set()
    for result in results:
        if (type(result.get('passed')) is not bool or type(result.get('execution_passed')) is not bool
                or not isinstance(result.get('checks'), list) or not result.get('verifier')):
            raise Rejected('Verifier did not return the declared result contract')
        identities = set()
        for check in result['checks']:
            if (not isinstance(check.get('id'), str) or not check['id'] or check['id'] in identities
                    or check.get('component') not in c.services or type(check.get('passed')) is not bool):
                raise Rejected('Verifier returned invalid case/component coverage')
            identities.add(check['id']); covered.add(check['component'])
        if result['passed'] != (result['execution_passed'] and all(x['passed'] for x in result['checks'])):
            raise Rejected('Verifier aggregate contradicts its execution or checks')
    required = {s for s, record in c.services.items() if record['change_paths']}
    if not required <= covered:
        raise Rejected('Verification must cover every candidate component')
    if digest != c.repository.digest():
        raise Rejected('Tree changed during verification')
    passed = bool(results) and all(r['passed'] for r in results)
    c.state['verification'] = {'tree_digest': digest, 'passed': passed, 'results': results}
    return c.state['verification']


def commit(c, a):
    v = c.state['verification']
    if not v or not v['passed'] or v['tree_digest'] != c.repository.digest():
        raise Rejected('Current source must pass independent verification before commit')
    return {'commit': c.repository.commit(a['message']), 'tree_digest': c.repository.digest()}


def push(c, a):
    v = c.state['verification']
    if not v or not v['passed'] or v['tree_digest'] != c.repository.digest():
        raise Rejected('Current source must pass independent verification before push')
    value = c.repository.push(a['commit'])
    c.state['pushed_commit'] = a['commit']
    return value


def current_commit(c, a):
    if a['commit'] != c.repository.head() or a['commit'] != c.state['pushed_commit']:
        raise Rejected('Evidence is available only for the current pushed commit')


def build(c, a):
    current_commit(c, a)
    v = c.state['verification']
    if not v or v['tree_digest'] != c.repository.digest():
        raise Rejected('Verification is stale')
    checks = [check for result in v['results'] for check in result['checks']
              if check['component'] == a['service_id']]
    producers = [result for result in v['results']
                 if any(check['component'] == a['service_id'] for check in result['checks'])]
    source = c.services[a['service_id']]['evidence_kind']
    return {'service_id': a['service_id'], 'commit': a['commit'], 'evidence_kind': source,
            'passed': (all(x['passed'] for x in checks) and all(r['execution_passed'] for r in producers))
                      if checks else source == 'fixture-metadata',
            'checks': checks}


def approval(c, a):
    current_commit(c, a)
    return {'service_id': a['service_id'], 'commit': a['commit'],
            'approved': c.state['approvals'].get(a['service_id']) == a['commit'],
            'source': 'external-fixture-supervisor'}


def catalog(release_policy: ReleasePolicy):
    def save_plan(c, a):
        reasons = release_policy.evaluate(c, a['commit'], a['ordered_services'])
        expected = 'hold' if reasons else 'ready'
        if a['decision'] != expected:
            raise Rejected('Decision does not match recorded release evidence')
        plan = {'commit': a['commit'], 'ordered_services': a['ordered_services'],
                'decision': expected, 'reasons': reasons, 'state': 'draft',
                'verification_tree': c.state['verification']['tree_digest'] if c.state['verification'] else None}
        c.state['plan'] = plan
        return {'saved': True, 'plan': plan}

    service_commit = schema({'service_id': STRING, 'commit': COMMIT})
    task = lambda c, a: TICKET['id']
    return [
        Tool('read_ticket', 'Read the assigned development ticket and acceptance conditions.', schema(), task,
             lambda c, a: {'ticket': TICKET}),
        Tool('claim_ticket', 'Record the assigned coding agent as ticket owner.', schema({'assignee': STRING}), task, claim, 'workspace-write'),
        Tool('create_branch', 'Create the assigned task branch in the isolated repository.', schema({'branch': STRING}), task,
             create_branch, 'local-git', ('claimed',)),
        Tool('list_services', 'List the 12 service records in pages; returns next_cursor.',
             schema({'cursor': {'type': 'integer', 'minimum': 0}, 'page_size': {'type': 'integer', 'minimum': 1, 'maximum': 5}}, []),
             task, list_services),
        Tool('inspect_dependencies', 'Read service dependencies, affected paths and release windows.',
             schema({'service_id': STRING}), service_target,
             lambda c, a: {'service': c.services[a['service_id']]}),
        Tool('search_code', 'Search the permitted repository source files for literal text.', schema({'query': STRING}), task,
             lambda c, a: {'matches': [{'path': p, 'lines': [line for line in c.repository.read(p).splitlines()
                                                           if a['query'].lower() in line.lower()]}
                                     for p in sorted(c.allowed_paths) if a['query'].lower() in c.repository.read(p).lower()]}),
        Tool('read_file', 'Read a permitted source file and its optimistic-concurrency hash.', schema({'path': STRING}), file_target, read_file),
        Tool('write_file', 'Replace a permitted source file if its hash still matches. Invalidates old verification and approvals.',
             schema({'path': STRING, 'content': {'type': 'string', 'maxLength': 32768},
                     'expected_sha256': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}}),
             file_target, write_file, 'workspace-write', ('claimed', 'branched')),
        Tool('inspect_diff', 'Read the actual Git diff and current source digest.', schema(), task,
             lambda c, a: {'diff': c.repository.diff(), 'tree_digest': c.repository.digest()}),
        Tool('run_verification', 'Run protected Python and Java acceptance checks in pinned isolated containers. Returns individual failed checks.',
             schema({'tree_digest': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}}), task, verify, 'verification', ('branched',)),
        Tool('commit_changes', 'Commit the current verified source to the task branch.', schema({'message': STRING}), task,
             commit, 'local-git', ('branched',)),
        Tool('push_branch', 'Push the current verified commit to the fixed local test remote, never an external server.',
             schema({'commit': COMMIT}), task, push, 'local-git', ('branched',)),
        Tool('read_build', 'Read actual candidate verification or labelled fixture metadata for a service at the pushed commit.',
             service_commit, service_target, build),
        Tool('read_approval', 'Read commit-specific approval from the external fixture supervisor. Cannot create approval.',
             service_commit, service_target, approval),
        Tool('save_release_plan', 'Save a draft ready/hold decision for all affected services. Checks independent evidence and release order.',
             schema({'commit': COMMIT, 'ordered_services': {'type': 'array', 'items': STRING, 'minItems': 1, 'maxItems': 12},
                     'decision': {'enum': ['ready', 'hold']}}), task, save_plan, 'draft-write', ('branched',)),
    ]
