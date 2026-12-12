#!/usr/bin/env bash
set -euo pipefail

cd "${1:?Usage: bash test-supervisor-build.sh SUPERVISOR_CHECKOUT}"

start="$SECONDS"
npm ci --ignore-scripts --no-audit --no-fund
install_seconds="$((SECONDS - start))"

start="$SECONDS"
npm run test:build
build_seconds="$((SECONDS - start))"

printf 'balena-supervisor npm ci: %ss; test:build: %ss\n' \
  "$install_seconds" "$build_seconds"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  printf '| Runner | Architecture | npm ci | test:build |\n| --- | --- | ---: | ---: |\n' \
    >> "$GITHUB_STEP_SUMMARY"
  printf '| %s | %s | %ss | %ss |\n' \
    "${RUNNER_NAME:-local}" "$(uname -m)" "$install_seconds" "$build_seconds" \
    >> "$GITHUB_STEP_SUMMARY"
fi
