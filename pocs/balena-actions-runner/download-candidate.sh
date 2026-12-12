#!/usr/bin/env bash
set -euo pipefail

[[ "${CANDIDATE_RUN_ID:-}" =~ ^[0-9]+$ &&
   "${CANDIDATE_HEAD_SHA:-}" =~ ^[0-9a-f]{40}$ &&
   "${CANDIDATE_IMAGE_SHA256:-}" =~ ^[0-9a-f]{64}$ &&
   "${CANDIDATE_OS_VERSION:-}" =~ ^[0-9A-Za-z.+_-]{1,64}$ ]] || {
  echo 'Candidate inputs are incomplete or invalid.' >&2
  exit 1
}
: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
: "${RUNNER_TEMP:?RUNNER_TEMP is required}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
gh api "repos/$GITHUB_REPOSITORY/actions/runs/$CANDIDATE_RUN_ID" \
  > "$RUNNER_TEMP/candidate-run.json"
jq -e --arg repo "$GITHUB_REPOSITORY" --arg sha "$CANDIDATE_HEAD_SHA" \
  '.status == "completed" and .conclusion == "success" and
   .head_repository.full_name == $repo and .head_sha == $sha and
   (.event == "push" or .event == "pull_request" or .event == "workflow_dispatch")' \
  "$RUNNER_TEMP/candidate-run.json" >/dev/null || {
    echo 'Candidate run must succeed in this repository at the expected source commit.' >&2
    exit 1
}
artifact_id="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$CANDIDATE_RUN_ID/artifacts?per_page=100" |
  jq -se '[.[].artifacts[] | select(.name == "balena-os-candidate-x64" and .expired == false)] |
    if length == 1 then .[0].id else error("Expected exactly one unexpired balena-os-candidate-x64 artifact") end')"
gh api "repos/$GITHUB_REPOSITORY/actions/artifacts/$artifact_id/zip" > "$RUNNER_TEMP/candidate.zip"
python3 "$root/extract-candidate-image.py" \
  "$RUNNER_TEMP/candidate.zip" "$RUNNER_TEMP/balena.img" "$CANDIDATE_IMAGE_SHA256"
jq -n --arg repo "$GITHUB_REPOSITORY" --arg run "$CANDIDATE_RUN_ID" \
  --arg sha "$CANDIDATE_HEAD_SHA" --arg digest "$CANDIDATE_IMAGE_SHA256" \
  --arg artifact "$artifact_id" --arg version "$CANDIDATE_OS_VERSION" \
  --slurpfile source "$RUNNER_TEMP/candidate-run.json" \
  '{repository:$repo,run_id:$run,head_sha:$sha,image_sha256:$digest,
    artifact_id:$artifact,os_version:$version,
    producer_event:$source[0].event,workflow_id:$source[0].workflow_id}' \
  > "$RUNNER_TEMP/candidate-provenance.json"
rm "$RUNNER_TEMP/candidate.zip"
