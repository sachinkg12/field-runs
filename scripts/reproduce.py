#!/usr/bin/env python3
"""Run commands declared by experiments; default verification is provider-free."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list',action='store_true')
    parser.add_argument('--experiment',default='all')
    parser.add_argument('--mode',default='verify')
    args=parser.parse_args()
    entries=json.loads((ROOT/'experiments.json').read_text())['experiments']
    catalog=[{**entry,'commands':json.loads((ROOT/entry['path']/'experiment.json').read_text())['commands']}
             for entry in entries]
    if args.list:
        for item in catalog: print(item['id']+': '+', '.join(item['commands']))
        return
    selected=[x for x in catalog if args.experiment=='all' or x['id']==args.experiment]
    if not selected: parser.error('Unknown experiment')
    # Reject an unsupported mode before starting any of the selected experiments.
    if any(args.mode not in x['commands'] for x in selected): parser.error('Mode not available for every selected experiment')
    runs=[]
    for item in selected:
        command=item['commands'][args.mode]
        if not command['provider_free']: parser.error('Shared automation accepts only provider-free commands; use the experiment README for live runs')
        started=time.monotonic()
        result=subprocess.run(command['argv'],cwd=ROOT/item['path'])
        runs.append({'experiment':item['id'],'mode':args.mode,'exit_code':result.returncode,
                     'seconds':round(time.monotonic()-started,3)})
        if result.returncode: break
    path=ROOT/'.runs/catalog-verification.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({'checked_at':datetime.now(timezone.utc).isoformat(),'runs':runs},indent=2)+'\n')
    raise SystemExit(next((x['exit_code'] for x in runs if x['exit_code']),0))


if __name__=='__main__': main()
