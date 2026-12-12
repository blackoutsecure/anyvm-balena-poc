#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${CANDIDATE_RUN_ID:-}${CANDIDATE_HEAD_SHA:-}${CANDIDATE_IMAGE_SHA256:-}${CANDIDATE_OS_VERSION:-}" ]]; then
  printf 'candidate=false\nversion=9.1.2\n' >> "${GITHUB_OUTPUT:?}"
elif [[ "${CANDIDATE_RUN_ID:-}" =~ ^[0-9]+$ &&
        "${CANDIDATE_HEAD_SHA:-}" =~ ^[0-9a-f]{40}$ &&
        "${CANDIDATE_IMAGE_SHA256:-}" =~ ^[0-9a-f]{64}$ &&
        "${CANDIDATE_OS_VERSION:-}" =~ ^[0-9A-Za-z.+_-]{1,64}$ ]]; then
  printf 'candidate=true\nversion=%s\n' "$CANDIDATE_OS_VERSION" >> "${GITHUB_OUTPUT:?}"
else
  echo 'Provide a numeric run ID, full lowercase commit SHA, image SHA-256, and expected OS version together.' >&2
  exit 1
fi
