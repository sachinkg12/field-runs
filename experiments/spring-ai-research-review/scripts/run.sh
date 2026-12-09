#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$project_dir"
studio_jar=studio-server/target/studio-server-0.1.0-SNAPSHOT.jar
research_jar=research-server/target/research-server-0.1.0-SNAPSHOT.jar
if [[ ! -f "$studio_jar" || ! -f "$research_jar" ]]; then printf 'Run ./scripts/build.sh first.\n' >&2; exit 1; fi
mkdir -p .studio/logs
java -jar "$research_jar" > .studio/logs/research.log 2>&1 &
research_pid=$!
java -jar "$studio_jar" > .studio/logs/studio.log 2>&1 &
studio_pid=$!
cleanup() { kill "$studio_pid" "$research_pid" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
printf 'Speaking Studio: http://127.0.0.1:%s\nResearch service: http://127.0.0.1:%s\nLogs: %s/.studio/logs\nPress Ctrl+C to stop both services.\n' "${STUDIO_PORT:-8090}" "${RESEARCH_PORT:-8091}" "$project_dir"
wait "$studio_pid"
