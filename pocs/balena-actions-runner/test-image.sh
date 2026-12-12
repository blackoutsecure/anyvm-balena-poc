#!/usr/bin/env bash
set -euo pipefail

image="${1:?Usage: bash test-image.sh IMAGE amd64|arm64}"
expected_arch="${2:?Usage: bash test-image.sh IMAGE amd64|arm64}"

case "$expected_arch" in
  amd64|arm64) ;;
  *) printf 'Unsupported test architecture: %s\n' "$expected_arch" >&2; exit 1 ;;
esac

actual_arch="$(docker image inspect "$image" --format '{{.Architecture}}')"
if [ "$actual_arch" != "$expected_arch" ]; then
  printf 'FAIL: expected %s image, got %s\n' "$expected_arch" "$actual_arch" >&2
  exit 1
fi

version="$(docker run --rm --platform "linux/$expected_arch" --network none \
  --user 10001:10001 --entrypoint ./bin/Runner.Listener "$image" --version)"
if [ "$version" != 2.338.2 ]; then
  printf 'FAIL: unexpected runner version: %s\n' "$version" >&2
  exit 1
fi

expect_failure() {
  local description="$1" expected="$2" output
  shift 2
  if output="$(docker run --rm --platform "linux/$expected_arch" \
    --network none --cap-drop ALL \
    --cap-add SETUID --cap-add SETGID \
    --security-opt no-new-privileges:true "$@" "$image" 2>&1)"; then
    printf 'FAIL: %s unexpectedly succeeded\n' "$description" >&2
    exit 1
  fi
  if ! grep -Fq "$expected" <<<"$output"; then
    printf 'FAIL: %s did not report the expected error\n%s\n' "$description" "$output" >&2
    exit 1
  fi
}

expect_failure "missing registration token" "RUNNER_REGISTRATION_TOKEN is required" \
  -e RUNNER_REPOSITORY_URL=https://github.com/example/private \
  -e RUNNER_LABEL=balena-poc-0123456789abcdef
expect_failure "non-GitHub repository" "must be a GitHub repository URL" \
  -e RUNNER_REPOSITORY_URL=https://example.com/example/private \
  -e RUNNER_REGISTRATION_TOKEN=not-a-secret \
  -e RUNNER_LABEL=balena-poc-0123456789abcdef
expect_failure "non-unique runner label" "RUNNER_LABEL must be balena-poc-" \
  -e RUNNER_REPOSITORY_URL=https://github.com/example/private \
  -e RUNNER_REGISTRATION_TOKEN=not-a-secret \
  -e RUNNER_LABEL=self-hosted

printf 'Runner image validation passed\n'
