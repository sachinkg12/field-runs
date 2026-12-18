#!/usr/bin/env python3
"""Build the local experiment and launch one declared verification or measurement mode."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
MAIN = "dev.fieldruns.toolsearch.Main"


def build(offline=False):
    command = ["mvn", "-B", "-q", "-Dstyle.color=never"]
    if offline:
        command.append("-o")
    subprocess.run([*command, "test", "dependency:build-classpath",
                    "-Dmdep.outputFile=target/classpath.txt"], cwd=ROOT, check=True)


def launch(*args, env=None):
    classpath = os.pathsep.join([str(ROOT / "target/classes"),
                                 (ROOT / "target/classpath.txt").read_text().strip()])
    return subprocess.run(["java", "-cp", classpath, MAIN, *args], cwd=ROOT, env=env, check=True,
                          stdout=subprocess.PIPE, text=True)


def frozen_sources():
    sources = [ROOT / "pom.xml", ROOT / "reproduce.py", ROOT / "review.py",
               *sorted((ROOT / "src").rglob("*.java"))]
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}


def verify_source(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "source-hashes.json"
    manifest = frozen_sources()
    snapshot = directory / "source"
    if path.exists():
        if manifest != json.loads(path.read_text()):
            raise SystemExit("Current source differs from the frozen study source")
        for relative, digest in manifest.items():
            if hashlib.sha256((snapshot / relative).read_bytes()).hexdigest() != digest:
                raise SystemExit(f"Frozen source changed: {relative}")
    else:
        for relative, digest in manifest.items():
            content = (ROOT / relative).read_bytes()
            if hashlib.sha256(content).hexdigest() != digest:
                raise SystemExit(f"Source changed during snapshot: {relative}")
            target = snapshot / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(content)
        with path.open("x") as output:
            json.dump(manifest, output, indent=2)
            output.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["verify", "schedule", "rehearse", "live"])
    parser.add_argument("--provider", choices=["claude", "openai"], default="claude")
    parser.add_argument("--offline-build", action="store_true")
    parser.add_argument("--phase", choices=["initial", "repeat", "cache"])
    parser.add_argument("--approved-usd")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.mode == "live":
        if not (args.phase and args.approved_usd and args.out):
            parser.error("live requires --phase, --approved-usd and --out")
        directory = args.out.resolve()
        if not directory.is_relative_to(ROOT / ".runs"):
            parser.error("live output must be under this experiment's ignored .runs folder")
        key = "OPENAI_API_KEY" if args.provider == "openai" else "ANTHROPIC_API_KEY"
        if not os.environ.get(key):
            parser.error(f"set {key} through your secret store")
        verify_source(directory)
        build(args.offline_build)
        # Stream each completed outcome to the caller. The journal is written by the Java process.
        classpath = os.pathsep.join([str(ROOT / "target/classes"),
                                     (ROOT / "target/classpath.txt").read_text().strip()])
        entry = ("dev.fieldruns.toolsearch.OpenAiMain", args.phase) if args.provider == "openai" else (MAIN, "live", args.phase)
        subprocess.run(["java", "-cp", classpath, *entry, args.approved_usd, str(directory)], cwd=ROOT, check=True)
        return

    build(args.offline_build)
    if args.mode == "verify":
        return
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)
    output = launch(args.mode, env=env).stdout
    payload = json.loads(output)
    if args.mode == "rehearse" and (payload.get("providerRequests"), payload.get("taskRuns")) != (0, 126):
        raise SystemExit("Incomplete prepared run")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
    else:
        print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
