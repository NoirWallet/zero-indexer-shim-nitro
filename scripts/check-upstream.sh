#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/sources.sh"
scratch=$(mktemp -d "$work/pristine.XXXXXX")
mkdir "$scratch/tree"
checkout "$upstream_cache" ShieldedLabs/zero-indexer "$upstream_tag" "$upstream" "$scratch/tree"
[[ $(cat "$scratch/tree/shim/deploy/EXPECTED_SHA256") == "$original" ]] || exit 2
(cd "$work/$upstream_cache" && sh shim/deploy/assemble.sh "$scratch/context")
docker build --no-cache --platform linux/amd64 --target export \
    -f "$scratch/context/shim/deploy/Containerfile" --output "type=local,dest=$scratch/export" "$scratch/context"
echo "$original  $scratch/export/zero-indexer-shim" | shasum -a 256 -c -
