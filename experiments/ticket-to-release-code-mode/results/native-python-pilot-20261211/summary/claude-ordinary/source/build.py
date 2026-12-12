"""Fresh Java builds bound to source hashes; no cached bytecode is assumed current."""
from pathlib import Path
import hashlib
import json
import subprocess
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent


def java_sources(root=ROOT):
    paths = [root / 'java/pom.xml', *(root / 'java/src').rglob('*.java')]
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def class_hashes(root=ROOT):
    paths = sorted((root / 'java/target/classes').rglob('*.class'))
    if not paths:
        raise RuntimeError('No compiled application classes')
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def build_java(out, root=ROOT):
    before = java_sources(root)
    out.mkdir(parents=True, exist_ok=True)
    with (out / 'java-build.log').open('w') as log:
        result = subprocess.run(['mvn', '-B', '-q', '-f', 'java/pom.xml', 'clean', 'test',
            'dependency:build-classpath', '-Dmdep.outputFile=target/classpath.txt'], cwd=root,
            stdout=log, stderr=subprocess.STDOUT, timeout=300)
    if result.returncode:
        raise RuntimeError('Fresh Java build/tests failed; inspect java-build.log')
    if before != java_sources(root):
        raise RuntimeError('Java sources changed during compilation')
    suites = [ElementTree.parse(p).getroot() for p in (root / 'java/target/surefire-reports').glob('TEST-*.xml')]
    if not suites or any(int(s.get('failures', '0')) or int(s.get('errors', '0')) or int(s.get('skipped', '0')) for s in suites):
        raise RuntimeError('Java test report missing or unsuccessful')
    report = {'passed': True, 'source_sha256': before, 'class_sha256': class_hashes(root),
              'tests': sum(int(s.get('tests', '0')) for s in suites), 'clean_build': True}
    (out / 'java-build.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
