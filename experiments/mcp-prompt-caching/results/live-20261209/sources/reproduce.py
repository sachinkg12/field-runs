#!/usr/bin/env python3
"""Recompute saved results, challenge the auditor, or run the actual local clients."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from audit_study_v2 import audit

def check_reference_source(run):
    metadata = json.loads((run / 'run.json').read_text())
    for relative, expected in metadata['source_hashes'].items():
        source = run / 'sources' / relative
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise RuntimeError('Recorded producing source changed: ' + relative)
        if hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() != expected:
            raise RuntimeError('Active source/fixture differs from the recorded run: ' + relative)


def recorded(run):
    check_reference_source(run)
    report = audit(run, current_source=True)
    report['verification_mode'] = 'recorded provider responses; no provider calls made by this command'
    return report


def negative_controls(run):
    from test_study_auditor_v2 import mutations
    recorded(run)  # Establish the unchanged baseline before attempting corruption.
    findings = []
    for label, mutate in mutations(run):
        with tempfile.TemporaryDirectory(prefix='field-runs-audit-') as directory:
            target = Path(directory) / 'recording'
            shutil.copytree(run, target)
            mutate(target)
            try:
                audit(target, current_source=False)
            except (RuntimeError, KeyError, ValueError) as error:
                findings.append({'case': label, 'rejected': True, 'reason': str(error)[:200]})
            else:
                raise RuntimeError('Corrupted evidence was accepted: ' + label)
    return {'baseline_passed': True, 'corrupted_copies_rejected': len(findings), 'cases': findings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['recorded', 'negative-controls', 'rehearsal', 'live'])
    parser.add_argument('--out', type=Path)
    parser.add_argument('--allow-paid', action='store_true', help='Required for live provider requests')
    parser.add_argument('--budget-usd', type=str, help='Explicit allowance for a new live run, without resetting older ledgers')
    args = parser.parse_args()
    if args.mode == 'live' and not args.allow_paid:
        parser.error('Live requests cost money. Add --allow-paid only after reviewing paid-config.json and the allowance ledger.')
    reference = ROOT / json.loads((ROOT / 'reference-run.json').read_text())['path'] if args.mode in {'recorded','negative-controls'} else None
    if args.mode == 'recorded':
        report = recorded(reference)
    elif args.mode == 'negative-controls':
        report = negative_controls(reference)
    else:
        from runtime_paths import maven_repository
        repository = maven_repository()
        repository.mkdir(parents=True, exist_ok=True)
        environment = {**os.environ, 'FIELD_RUNS_MAVEN_REPO': str(repository)}
        subprocess.run(['mvn', '-B', '-ntp', '-f', str(ROOT / 'java/pom.xml'),
            '-Dmaven.repo.local=' + str(repository), 'compile', 'dependency:build-classpath',
            '-Dmdep.outputFile=target/classpath.txt'], cwd=ROOT, env=environment, check=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        directory = args.out.resolve() if args.out else ROOT / '.runs' / (args.mode + '-' + stamp)
        command = [sys.executable, str(ROOT / 'run_study.py'), '--out', str(directory)]
        command += ['--live'] if args.mode == 'live' else ['--blocks', '1']
        if args.budget_usd:
            if args.mode != 'live': parser.error('--budget-usd applies only to live mode')
            command += ['--budget-usd', args.budget_usd]
        subprocess.run(command, cwd=ROOT, env=environment, check=True)
        report = audit(directory, current_source=True)
        report['run_directory'] = str(directory)
        report['note'] = ('Fresh provider run; outputs, cache activity and timing may differ.' if args.mode == 'live'
                          else 'Prepared model replies; real clients and MCP execution. Usage counters are fixtures, not measurements.')
    if args.out and args.mode in {'recorded', 'negative-controls'}:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + '\n')
    compact = {k:v for k,v in report.items() if k != 'cache_events'}
    print(json.dumps(compact, indent=2))


if __name__ == '__main__':
    main()
