#!/usr/bin/env bash
set -euo pipefail

fail() {
  printf 'ERROR: %s\n' "$1" >&2
  exit 1
}

[ "$(id -u)" -eq 0 ] || fail "The bootstrap must start as root to drop privileges"
[ -n "${RUNNER_REPOSITORY_URL:-}" ] || fail "RUNNER_REPOSITORY_URL is required"
[ -n "${RUNNER_REGISTRATION_TOKEN:-}" ] || fail "RUNNER_REGISTRATION_TOKEN is required"
[ -n "${RUNNER_LABEL:-}" ] || fail "RUNNER_LABEL is required"
[[ "$RUNNER_REPOSITORY_URL" =~ ^https://github\.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$ ]] ||
  fail "RUNNER_REPOSITORY_URL must be a GitHub repository URL"
[[ "$RUNNER_LABEL" =~ ^balena-poc-[0-9a-f]{16}$ ]] ||
  fail "RUNNER_LABEL must be balena-poc- followed by 16 lowercase hex digits"
[[ "$RUNNER_REGISTRATION_TOKEN" != *$'\n'* && "$RUNNER_REGISTRATION_TOKEN" != *$'\r'* ]] ||
  fail "RUNNER_REGISTRATION_TOKEN must be a single line"

registration_token="$RUNNER_REGISTRATION_TOKEN"
host_os_version="${BALENA_HOST_OS_VERSION:-}"
unset RUNNER_REGISTRATION_TOKEN

printf '%s\n' "$registration_token" |
  gosu runner env -i \
    HOME=/home/runner USER=runner LOGNAME=runner LANG=C.UTF-8 \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    /bin/bash -c '
      IFS= read -r ACTIONS_RUNNER_INPUT_TOKEN
      export ACTIONS_RUNNER_INPUT_TOKEN
      exec ./bin/Runner.Listener configure "$@"
    ' runner-config \
    --unattended --ephemeral --disableupdate --no-default-labels \
    --url "$RUNNER_REPOSITORY_URL" --name "$RUNNER_LABEL" --labels "$RUNNER_LABEL"
unset registration_token

exec gosu runner env -i \
  HOME=/home/runner USER=runner LOGNAME=runner LANG=C.UTF-8 \
  PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  "BALENA_HOST_OS_VERSION=$host_os_version" \
  ./bin/Runner.Listener run
