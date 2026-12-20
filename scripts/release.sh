#!/bin/bash
# Generate only from a clean, publicly identifiable checkout and two matching builds.
set -euo pipefail
cd "$(dirname "$0")/.."
cfg=${1:?tracked configuration}
url=${2:?public HTTPS repository URL}
dir=${3:-out/release}
[[ $url =~ ^https://[a-zA-Z0-9.-]+/[[:alnum:]_./-]+$ ]] || exit 2
[[ $(git rev-parse --show-toplevel) == "$PWD" && -z $(git status --porcelain) ]] || exit 2
git ls-files --error-unmatch "$cfg" >/dev/null
commit=$(git rev-parse --verify HEAD)
[[ $commit =~ ^[0-9a-f]{40}$ ]] || exit 2
jq -e '.stage == "production" or .stage == "test"' "$cfg" >/dev/null
test ! -e "$dir"
scripts/check-upstream.sh
PROFILE=stagex scripts/reproduce.sh "$cfg" "$dir"
[[ $(git rev-parse HEAD) == "$commit" && -z $(git status --porcelain) ]] || exit 2
jq -e --arg commit "$commit" '.deploymentCommit == $commit and .identicalBytes' "$dir/comparison.json" >/dev/null
jq --arg url "$url" --arg commit "$commit" '{sourceUrl:$url,commit:$commit,pcrs}' "$dir/comparison.json" > "$dir/a/release.json"
cp "$dir/a/release.json" "$dir/release.json"
