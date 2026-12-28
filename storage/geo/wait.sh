#!/usr/bin/env bash
set -euo pipefail
for _ in {1..120}; do
    count=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID/artifacts?name=$1-$GITHUB_RUN_ATTEMPT" --jq '.artifacts | length' || true)
    if [[ $count == 1 ]]; then exit 0; fi
    sleep 5
done
echo "Timed out waiting for $1" >&2
exit 1
