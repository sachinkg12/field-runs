#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$project_dir"
maven_args=(-B -ntp)
if [[ -n "${STUDIO_MAVEN_REPO:-}" ]]; then maven_args+=("-Dmaven.repo.local=$STUDIO_MAVEN_REPO"); fi
(cd ui && npm ci --no-audit --no-fund && npm run build)
python3 -m unittest discover -s scripts/tests
mvn "${maven_args[@]}" verify
python3 scripts/update-coverage.py
# Embed the just-verified coverage and UI in the executable server; do not rerun tests.
mvn "${maven_args[@]}" -DskipTests package
printf 'Built Speaking Studio. Start it with ./scripts/run.sh\n'
