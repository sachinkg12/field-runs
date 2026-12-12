#!/usr/bin/env python3
"""Check portable experiment entries and scan files intended for sharing."""
import json
import hashlib
import base64
import gzip
import os
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
IGNORED={'.git','.private','.venv','.cache','.runs','.wrangler','node_modules','target','__pycache__','.studio','dist','test-results','playwright-report'}


def validate_catalog(root):
    catalog=json.loads((root/'experiments.json').read_text())
    seen=set()
    for entry in catalog['experiments']:
        if entry['id'] in seen: raise ValueError('Duplicate experiment ID')
        seen.add(entry['id'])
        path=(root/entry['path']).resolve()
        if not path.is_relative_to(root.resolve()): raise ValueError('Experiment path escapes the repository')
        metadata=json.loads((path/'experiment.json').read_text())
        if metadata['id']!=entry['id']: raise ValueError('Mismatched experiment ID')
        if not (path/'README.md').is_file(): raise ValueError('Missing experiment README')
        if not any((path/name).is_file() for name in ['LICENSE','LICENSE.txt']): raise ValueError('Missing license')
        if 'verify' not in metadata['commands']: raise ValueError('Missing verification command')
        for name,command in metadata['commands'].items():
            argv=command['argv']
            if not argv or not all(isinstance(x,str) and x for x in argv): raise ValueError('Invalid command arguments')
            if not command['provider_free']: raise ValueError('Shared catalog must not run paid commands')
            if len(argv)<2 or not (path/argv[1]).is_file(): raise ValueError('Command script is missing')
    return len(seen)


def publication_files(root):
    """Honor Git exclusions, but still inspect ignored files already tracked."""
    try:
        top=subprocess.check_output(['git','-C',str(root),'rev-parse','--show-toplevel'],stderr=subprocess.DEVNULL,text=True).strip()
        if Path(top).resolve()==root.resolve():
            names=subprocess.check_output(['git','-C',str(root),'ls-files','--cached','--others','--exclude-standard','-z'])
            return [root/os.fsdecode(name) for name in names.split(b'\0') if name]
    except subprocess.CalledProcessError:
        pass
    files=[]
    for directory,dirs,names in os.walk(root):
        dirs[:]=[d for d in dirs if d not in IGNORED]
        files.extend(Path(directory)/name for name in names)
    return files


def scan_files(root):
    patterns=[('provider credential',re.compile(rb'sk-(?:ant-|proj-)[A-Za-z0-9_-]{24,}')),
              ('GitHub credential',re.compile(rb'(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})')),
              ('private key',re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'))]
    policy=subprocess.run(['git','-C',str(root),'config','--get','fieldruns.forbiddenDocTerms'],
                          capture_output=True,text=True)
    forbidden=[term.strip().encode().lower() for term in policy.stdout.split(',') if term.strip()]
    # Names in prose, URLs and headings are words. A matching byte sequence
    # embedded inside a dependency checksum is not a reference to a venue.
    forbidden_words=[re.compile(rb'(?<![a-z0-9])'+re.escape(term)+rb'(?![a-z0-9])') for term in forbidden]
    findings=[];count=0
    for path in publication_files(root):
        name=path.name
        if not path.exists() and not path.is_symlink():continue
        relative=str(path.relative_to(root))
        if name=='.DS_Store' or name.endswith(('.pyc','.tsbuildinfo')): continue
        if path.is_symlink(): findings.append((relative,'symlink needs review'));continue
        if name=='.env' or (name.startswith('.env.') and name!='.env.example'):
            findings.append((relative,'environment file must not be shared'));continue
        data=path.read_bytes();count+=1
        inspected=[data]
        if path.suffix.lower()=='.gz':
            try:inspected.append(gzip.decompress(data))
            except (OSError,EOFError):findings.append((relative,'invalid compressed recording'))
        if path.suffix.lower()=='.json':
            try:
                def decode_captures(value):
                    if isinstance(value,dict):
                        for key,item in value.items():
                            if key.endswith('base64') and isinstance(item,str):
                                try:inspected.append(base64.b64decode(item,validate=True))
                                except (ValueError,base64.binascii.Error):pass
                            else:decode_captures(item)
                    elif isinstance(value,list):
                        for item in value:decode_captures(item)
                decode_captures(json.loads(data))
            except (ValueError,UnicodeDecodeError):pass
        for label,pattern in patterns:
            if any(pattern.search(content) for content in inspected):findings.append((relative,label))
        if path.suffix.lower() in {'.md','.txt','.html','.json','.csv','.yml','.yaml','.gz'}:
            if any(pattern.search(content.lower()) for content in inspected for pattern in forbidden_words):
                findings.append((relative,'venue-specific material must not be published'))
        if any(str(Path.home()).encode() in content for content in inspected):
            findings.append((relative,'private local-machine path'))
    if findings: raise ValueError('Sharing check failed (values suppressed): '+json.dumps(findings))
    return count


def verify_recorded_files(root):
    root=Path(root).resolve()
    count=0
    for manifest in root.glob('experiments/*/recorded-files.sha256'):
        for line in manifest.read_text().splitlines():
            expected,relative=line.split('  ',1)
            path=(manifest.parent/relative).resolve()
            if not path.is_relative_to(manifest.parent.resolve()):raise ValueError('Recorded path escapes experiment')
            if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
                raise ValueError('Recorded file changed: '+str(path.relative_to(root)))
            count+=1
    return count


def main():
    report={'experiments':validate_catalog(ROOT),'files_checked':scan_files(ROOT),
            'recorded_files_verified':verify_recorded_files(ROOT),'passed':True}
    print(json.dumps(report,indent=2))


if __name__=='__main__': main()
