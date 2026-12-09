#!/usr/bin/env python3
"""Run complete provider-free checks before a push; require current live evidence."""
from datetime import datetime,timezone
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def required_results(experiment,metadata):
    for requirement in metadata.get('required_results',[]):
        path=(experiment/requirement['path']).resolve()
        if not path.is_relative_to(experiment.resolve()):raise RuntimeError('Result path escapes experiment')
        result=json.loads(path.read_text())
        for key,expected in requirement['equals'].items():
            if result.get(key)!=expected:
                raise RuntimeError('Required result mismatch: '+key)


def main():
    checks=[]
    commands=[
        ['python3','scripts/verify_repository.py'],
        ['python3','-m','unittest','discover','-s','tests'],
    ]
    experiments=[]
    for entry in json.loads((ROOT/'experiments.json').read_text())['experiments']:
        directory=ROOT/entry['path']
        metadata=json.loads((directory/'experiment.json').read_text())
        experiments.append((directory,metadata))
        for mode in metadata['pre_push']:
            commands.append(['python3','scripts/reproduce.py','--experiment',entry['id'],'--mode',mode])
    output=ROOT/'.runs/pre-push';output.mkdir(parents=True,exist_ok=True)
    for index,command in enumerate(commands):
        name=f'{index+1:02d}'
        print('Checking:', ' '.join(command),flush=True)
        started=time.monotonic()
        with (output/(name+'.log')).open('w') as log:
            result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        checks.append({'command':command,'exit_code':result.returncode,
                       'seconds':round(time.monotonic()-started,3)})
        report={'checked_at':datetime.now(timezone.utc).isoformat(),
                'passed':False,'checks':checks}
        (output/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
        if result.returncode:
            print((output/(name+'.log')).read_text()[-5000:])
            raise SystemExit(result.returncode)
    for directory,metadata in experiments:required_results(directory,metadata)
    report['passed']=True
    (output/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print('All pre-push checks passed. No paid requests were made by this hook.',flush=True)


if __name__=='__main__':main()
