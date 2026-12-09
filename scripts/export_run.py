#!/usr/bin/env python3
"""Export auditor inputs while excluding local assignments and process logs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
EXPERIMENT=ROOT/'experiments/mcp-prompt-caching'
sys.path.insert(0,str(EXPERIMENT))
from audit_study_v2 import audit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    parser.add_argument('--name',required=True)
    args=parser.parse_args()
    if Path(args.name).name!=args.name or args.name.startswith('.'):
        parser.error('Use a simple result-directory name')
    source=args.run.resolve()
    original=audit(source,current_source=True)
    if original['kind']!='paid' or original['tasks']!=216 or original['model_requests']!=432:
        raise RuntimeError('Public reference must be a complete live three-model, two-framework study')
    destination=EXPERIMENT/'results'/args.name
    destination.mkdir(parents=True,exist_ok=False)
    # These are the complete inputs read by the auditor. Worker assignments and
    # process logs are local runtime artifacts, not evidence used in its checks.
    for name in ['wire','tasks','executions','sources']:
        shutil.copytree(source/name,destination/name)
    for name in ['run.json','status.json','java-dependencies.json','provider-ledger.jsonl']:
        shutil.copy2(source/name,destination/name)
    exported=audit(destination,current_source=True)
    if exported!=original:raise RuntimeError('Export changed the derived result')
    (destination/'summary.json').write_text(json.dumps(exported,indent=2)+'\n')
    (destination/'EXPORT.json').write_text(json.dumps({
        'method':'Copied the complete result-auditor inputs without rewriting request or response bodies.',
        'omitted':'Local worker assignments, process logs and model-availability metadata.',
        'audit_matches_original':True,
    },indent=2)+'\n')
    (EXPERIMENT/'reference-run.json').write_text(json.dumps({'path':str(destination.relative_to(EXPERIMENT))},indent=2)+'\n')
    files=sorted(p for p in (EXPERIMENT/'results').rglob('*') if p.is_file())
    (EXPERIMENT/'recorded-files.sha256').write_text(''.join(
        hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(EXPERIMENT))+'\n' for p in files))
    print(json.dumps({'exported':str(destination.relative_to(ROOT)),
                     'tasks':exported['tasks'],'requests':exported['model_requests'],
                     'estimated_usd':exported['estimated_usage_charge_usd']},indent=2))


if __name__=='__main__':main()
