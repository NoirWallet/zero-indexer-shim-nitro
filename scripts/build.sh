#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/sources.sh"
umask 022
cfg=${1:-config/lab.json}
out=${2:-out/lab}
[[ $cfg = /* ]] || cfg=$PWD/$cfg
[[ $out = /* ]] || out=$PWD/$out
test ! -e "$out" || { echo "Output exists: $out" >&2; exit 1; }
python3 "$root/build/eif.py" validate "$cfg"
scratch=$(mktemp -d "$work/cold.XXXXXX")
echo "clean build in $scratch"
prepare "$scratch/src"
mkdir "$scratch"/{nitro,gvisor,bin}
checkout nitro aws/aws-nitro-enclaves-cli v1.5.4 "$nitro" "$scratch/nitro"
checkout gvisor containers/gvisor-tap-vsock v0.9.1 "$gvisor" "$scratch/gvisor"
GOCACHE="$scratch/go" bash "$root/build/network.sh" "$scratch/gvisor" "$scratch/bin"
export SOURCE_DATE_EPOCH=1
profile=${PROFILE:-stagex}
case "$profile" in
stagex)
    src=$scratch/src
    docker build --no-cache --platform linux/amd64 --target export --build-arg CARGO_FEATURES= \
        -f "$src/shim/deploy/Containerfile" --output "type=local,dest=$scratch/export" "$src"
    cp "$scratch/export/zero-indexer-shim" "$scratch/bin/shim" ;;
mac-cross)
    export CARGO_HOME="${CARGO_HOME:-$scratch/cargo}"
    (cd /tmp
     cargo +1.96.0 fetch --locked --manifest-path "$scratch/src/shim/Cargo.toml" --target x86_64-unknown-linux-musl
     bash "$root/build/musl.sh" "$scratch/src" "$scratch/bin") ;;
*) echo 'unknown build profile' >&2; exit 1 ;;
esac
python3 "$root/build/eif.py" "$scratch/nitro/blobs/x86_64" "$scratch/bin" "$cfg" "$out"
cp "$scratch/bin/gvproxy" "$out/"
cp "$scratch/bin/shim" "$out/"
cp "$cfg" "$out/config.json"
"$root/scripts/describe.sh" "$out/candidate.eif" >"$out/describe.json"
python3 "$root/build/report.py" "$out" "$profile" "$upstream" "$nitro" "$gvisor" "$scratch/src/shim/deploy/Containerfile"
