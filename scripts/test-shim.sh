#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/sources.sh"
tmp=$(mktemp -d "$work/tests.XXXXXX")
prepare "$tmp/src"
export CARGO_HOME=${CARGO_HOME:-$work/cargo} CARGO_TARGET_DIR=$work/target CARGO_PROFILE_TEST_DEBUG=0
cd /tmp
cargo +1.96.0 test --locked -j4 --manifest-path "$tmp/src/shim/Cargo.toml" --no-fail-fast
# v0.3.0 moved the framing and lane tests to a sibling crate.
cargo +1.96.0 test --locked -j4 --manifest-path "$tmp/src/wire/Cargo.toml" --no-fail-fast
