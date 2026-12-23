#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
work="$root/.work"
mkdir -p "$work"
upstream=15206e145c70f9e8ac7a57cd6a470ef6a037779e
upstream_cache=upstream-v030
upstream_tag=v0.3.0
nitro=3e87565ead9fe3485aab39ef480d5e6f0635352e
gvisor=e161590892af8049457a588201bead5788f604fc
original=a61634fa9df3940e0c50331503d8d65cfff6d1d8e81412335af8223be1b29ffd
checkout() {
    local dir="$work/$1"
    if [[ ! -d "$dir/.git" ]]; then
        git clone --depth 1 --branch "$3" "https://github.com/$2.git" "$dir"
    fi
    [[ $(git -C "$dir" rev-parse HEAD) == "$4" ]] || { echo "unexpected $1 commit" >&2; exit 1; }
    git -C "$dir" archive "$4" | tar -x -C "$5"
}
prepare() {
    mkdir "$1"
    checkout "$upstream_cache" ShieldedLabs/zero-indexer "$upstream_tag" "$upstream" "$1"
    [[ $(cat "$1/shim/deploy/EXPECTED_SHA256") == "$original" ]] || exit 2
    (cd "$1" && GIT_CEILING_DIRECTORIES="$(dirname "$1")" git apply --whitespace=error "$root/patches/noir.patch")
    grep -q 'pub nitro_attestation: bool' "$1/shim/src/config.rs"
    cp "$root"/shim/src/{attestation,attestation_tls_test}.rs "$1/shim/src/"
    cp "$root/tests/loopback.cjs" "$1/shim/tests/"
    if [[ ${2:-direct} == direct ]]; then
        python3 "$root/build/direct.py" "$1/shim/Cargo.toml"
        cp "$root/build/Cargo.lock" "$1/shim/"
    fi
}
