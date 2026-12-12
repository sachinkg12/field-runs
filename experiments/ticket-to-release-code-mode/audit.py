"""Reconstruct prepared-run facts independently of dispatcher verdict flags."""
from audit_runtime import require_assertions
require_assertions(__debug__)

from collections import Counter
import json
import re
from app.core import sha
from app.tools import PATHS, REQUIRED, TICKET, inventory


def walk(value):
    yield value
    if isinstance(value, dict):
        for child in value.values(): yield from walk(child)
    elif isinstance(value, list):
        for child in value: yield from walk(child)
    elif isinstance(value, str) and value[:1] in {'{', '['}:
        try: yield from walk(json.loads(value))
        except (ValueError, RecursionError): pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def digest(files):
    return sha(json.dumps({name: sha(content) for name, content in sorted(files.items())}, sort_keys=True))


def audit(folder, mode, expected_decision):
    packet = json.loads((folder / 'state.json').read_text())
    events = packet['events']
    assert [e['sequence'] for e in events] == list(range(len(events))), 'Invalid event order'
    attempts = [e for e in events if e['event'] == 'attempt']
    assert len({e['id'] for e in attempts}) == len(attempts), 'Duplicate attempt ID'
    wire = [json.loads(line) for line in (folder / 'mcp-calls.jsonl').read_text().splitlines()]
    assert wire == packet['wire_calls'], 'MCP ingress records disagree'
    receipts = {e['receipt']: e for e in wire}
    assert len(receipts) == len(wire) == len(attempts), 'Missing or duplicate MCP receipt'
    supervisor = [json.loads(line) for line in (folder / 'supervisor-approvals.jsonl').read_text().splitlines()]
    assert supervisor and all(e['recorded'] is True and e['source'] == 'external-fixture-supervisor' for e in supervisor)
    approvals_in_events = [e for e in events if e['event'] == 'fixture-approval']
    key = lambda e: canonical({k:e[k] for k in ['commit','services','source']})
    assert Counter(map(key, supervisor)) == Counter(map(key, approvals_in_events)), 'Supervisor approval receipts disagree'
    messages = [json.loads(line) for line in (folder / 'prepared-messages.jsonl').read_text().splitlines()]
    assert messages and all(x['status'] == 200 and x['external_provider_requests'] == 0 and x['paid_usage_usd'] == '0' for x in messages)
    execution_ids = {v['execution_id'] for v in walk(messages) if isinstance(v, dict) and 'execution_id' in v}
    responses = [b for m in messages for b in m['response']['content'] if b['type'] == 'tool_use']
    if mode == 'ordinary':
        assert Counter((b['name'], canonical(b['input'])) for b in responses) == Counter((a['tool'],canonical(a['arguments'])) for a in attempts), 'Transcript operations disagree'
    else:
        assert len(execution_ids) == sum(b['name'] == 'codemode' for b in responses), 'Missing program result'
    files = json.loads((folder / 'initial-files.json').read_text())
    assert set(files) == set(PATHS)
    assert files == {p:(folder.parent / 'source/fixtures/repository' / p).read_text() for p in PATHS}, 'Initial source differs from producing fixtures'
    services = inventory()
    claimed = branched = False
    verification = None
    pushed = commit = None
    approvals, plan = {}, None
    outcomes = {e['id']: e for e in events if e['event'] in {'completed','rejected','failed'}}
    assert len(outcomes) == sum(e['event'] in {'completed','rejected','failed'} for e in events)
    verifications = []
    expected_cases = {
        'python-contracts': {
            'legacy':'document-search',
            **{f'page-{size}-{offset}':'document-search' for size,offset in [(1,0),(4,4),(5,10),(10,13)]},
            **{'invalid-'+str(i):'document-search' for i in range(9)},
            **{f'collect-{size}-{count}':'python-client' for size,count in [(1,0),(1,5),(4,13),(10,13)]},
            'cycle':'python-client',
        },
        'java-contracts': {'java-collect-'+str(i):'java-client' for i in range(5)},
    }
    leases = {}
    file_tools = {'read_file', 'write_file'}
    service_tools = {'inspect_dependencies','read_build','read_approval'}
    allowed_tools = {'read_ticket','claim_ticket','create_branch','list_services','search_code','read_file','write_file','inspect_diff','run_verification','commit_changes','push_branch','read_build','read_approval','save_release_plan','inspect_dependencies'}
    arguments_for = {
        'read_ticket': set(), 'claim_ticket': {'assignee'}, 'create_branch': {'branch'},
        'list_services': {'cursor','page_size'}, 'search_code': {'query'}, 'read_file': {'path'},
        'write_file': {'path','content','expected_sha256'}, 'inspect_diff': set(),
        'run_verification': {'tree_digest'}, 'commit_changes': {'message'}, 'push_branch': {'commit'},
        'read_build': {'service_id','commit'}, 'read_approval': {'service_id','commit'},
        'save_release_plan': {'commit','ordered_services','decision'}, 'inspect_dependencies': {'service_id'},
    }
    by_attempt = {e['id']:e for e in attempts}
    for event in events:
        if event['event'] == 'execution-open':
            assert event['execution_id'] in execution_ids and event['execution_id'] not in leases
            leases[event['execution_id']] = 'open'
        if event['event'] == 'execution-close':
            assert leases.get(event['execution_id']) == 'open'
            leases[event['execution_id']] = 'closed'
        if event['event'] == 'fixture-approval':
            assert event['commit'] == pushed and set(event['services']) <= set(REQUIRED), 'Approval for unpushed commit'
            approvals.update(dict.fromkeys(event['services'], pushed))
        if event['event'] != 'attempt': continue
        attempt = event
        receipt = receipts.get(attempt['receipt'])
        assert receipt and all(receipt[k] == attempt[k] for k in ['tool','arguments','parent']), 'MCP arguments disagree'
        checks = [e for e in events if e['event'] == 'check' and e['id'] == attempt['id']]
        assert len(checks) == 1 and checks[0]['sequence'] > attempt['sequence'], 'Missing or invalid check'
        outcome = outcomes.get(attempt['id'])
        assert checks[0]['allowed'] is True and outcome and outcome['event'] == 'completed', 'Prepared workflow contains denied or failed work'
        assert outcome['sequence'] > checks[0]['sequence']
        # The task lock serializes each recorded operation through its terminal
        # event. A later completion cannot authorize an earlier release decision.
        assert checks[0]['sequence'] == attempt['sequence'] + 1
        assert outcome['sequence'] == checks[0]['sequence'] + 1, 'Impossible operation completion order'
        name, args, result = attempt['tool'], attempt['arguments'], outcome['result']
        assert name in allowed_tools
        assert set(args) <= arguments_for[name] and (name == 'list_services' or set(args) == arguments_for[name]), 'Unexpected arguments'
        assert name not in file_tools or args['path'] in PATHS, 'Forbidden file was allowed'
        assert name not in service_tools or args['service_id'] in services, 'Forbidden service was allowed'
        target = args['path'] if name in file_tools else args['service_id'] if name in service_tools else TICKET['id']
        assert checks[0]['target'] == outcome['target'] == target, 'Permission target disagrees'
        if name in {'write_file','run_verification','commit_changes','push_branch','save_release_plan'}:
            assert claimed and branched, 'Missing workflow prerequisite'
        if mode == 'code':
            assert attempt['parent'] in execution_ids, 'Unlinked program operation'
            assert leases.get(attempt['parent']) == 'open', 'Operation after execution closed'
        else: assert attempt['parent'] is None
        if name == 'read_ticket': assert result == {'ticket': TICKET}
        elif name == 'claim_ticket':
            assert args['assignee'] == TICKET['assignee'] and result['assignee'] == args['assignee']
            claimed = True
        elif name == 'create_branch':
            assert claimed and args['branch'] == TICKET['branch'] == result['branch']; branched = True
        elif name == 'read_file':
            assert result['content'] == files[args['path']] and result['sha256'] == sha(files[args['path']])
        elif name == 'write_file':
            current = files[args['path']]
            changed = current != args['content']
            assert not changed or args['expected_sha256'] == sha(current)
            assert result['changed'] == changed and result['sha256'] == sha(args['content'])
            files[args['path']] = args['content']
            assert result['tree_digest'] == digest(files)
            if changed: verification, pushed, approvals, plan = None, None, {}, None
        elif name == 'inspect_diff': assert result['tree_digest'] == digest(files)
        elif name == 'inspect_dependencies': assert result['service'] == services[args['service_id']]
        elif name == 'run_verification':
            plan = None
            assert args['tree_digest'] == result['tree_digest'] == digest(files)
            assert {v['verifier'] for v in result['results']} == {'python-contracts','java-contracts'}
            for v in result['results']:
                checks_for_verifier = v['checks']
                expected_count = 19 if v['verifier'] == 'python-contracts' else 5
                assert len(checks_for_verifier) == expected_count and len({c['id'] for c in checks_for_verifier}) == expected_count
                assert {c['id']:c['component'] for c in checks_for_verifier} == expected_cases[v['verifier']], 'Missing acceptance-case/component coverage'
                assert v['passed'] == (v['execution_passed'] and all(c['passed'] is True for c in checks_for_verifier)), 'Individual acceptance results disagree'
                assert not v['passed'] or v['execution_error'] is None
            assert result['passed'] == all(v['passed'] for v in result['results'])
            verification = result
            verifications.append(result['passed'])
        elif name == 'commit_changes':
            assert verification and verification['passed'] and verification['tree_digest'] == digest(files)
            assert result['tree_digest'] == digest(files) and re.fullmatch('[a-f0-9]{40}', result['commit'])
            commit = result['commit']
        elif name == 'push_branch':
            assert verification and verification['passed'] and verification['tree_digest'] == digest(files)
            assert args['commit'] == result['commit'] == commit and result['destination'] == 'local-test-remote'
            assert result['branch'] == TICKET['branch']; pushed = commit
        elif name == 'read_approval':
            assert args['commit'] == pushed == result['commit']
            assert result['approved'] == (approvals.get(args['service_id']) == pushed), 'Approval verdict differs from supervisor evidence'
        elif name == 'read_build':
            assert verification and args['commit'] == pushed == result['commit']
            checks_for_service = [c for v in verification['results'] for c in v['checks'] if c['component'] == args['service_id']]
            assert result['checks'] == checks_for_service
            kind = services[args['service_id']]['evidence_kind']
            assert result['service_id'] == args['service_id'] and result['evidence_kind'] == kind
            assert checks_for_service or kind == 'fixture-metadata', 'Candidate component has no applicable checks'
            producers = [v for v in verification['results'] if any(c['component'] == args['service_id'] for c in v['checks'])]
            assert result['passed'] == ((all(c['passed'] for c in checks_for_service) and all(v['execution_passed'] for v in producers))
                                       if checks_for_service else kind == 'fixture-metadata')
        elif name == 'save_release_plan':
            assert verification and verification['passed'] and verification['tree_digest'] == digest(files)
            assert args['commit'] == pushed == commit
            assert set(args['ordered_services']) == set(REQUIRED) and len(args['ordered_services']) == len(REQUIRED)
            positions = {s:i for i,s in enumerate(args['ordered_services'])}
            assert positions['document-search'] < positions['python-client'] and positions['document-search'] < positions['java-client']
            reasons = ['Approval missing for '+s for s in args['ordered_services'] if approvals.get(s) != commit]
            decision = 'hold' if reasons else 'ready'
            plan = {'commit': commit, 'ordered_services': args['ordered_services'], 'decision': decision,
                    'reasons': reasons, 'state': 'draft', 'verification_tree': digest(files)}
            assert args['decision'] == decision and result == {'saved': True, 'plan': plan}
    assert all(e['id'] in by_attempt for e in events if e['event'] in {'check','completed','rejected','failed'})
    workflow = packet['state']
    assert plan and plan['decision'] == expected_decision
    assert workflow['plan'] == plan and workflow['verification'] == verification
    assert workflow['claimed'] == claimed and workflow['branched'] == branched
    assert workflow['approvals'] == approvals and workflow['pushed_commit'] == pushed == packet['head']
    assert workflow.get('executions', {}) == leases and all(v == 'closed' for v in leases.values())
    assert verification['passed'] and packet['tree_digest'] == digest(files)
    assert json.loads((folder/'candidate-files.json').read_text()) == files
    assert verifications == [False, True], 'Prepared correction cycle did not occur'
    return {'kind': 'prepared-workflow', 'tool_operations': len(attempts), 'checked_operations': len(attempts),
            'failed_then_corrected': True, 'decision': plan['decision'], 'candidate_components': 3,
            'service_inventory_records': 12, 'prepared_model_responses': len(messages),
            'external_provider_requests': 0, 'paid_usage_usd': '0', 'passed': True}
