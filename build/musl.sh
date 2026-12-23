#!/bin/bash
# Native cross-build for development on arm64 macOS. Use the StageX profile for release.
set -euo pipefail
input=$(cd "$1" && pwd)
dest=$(cd "$2" && pwd)
test "$(x86_64-linux-musl-gcc -dumpfullversion)" = 9.2.0
# The sibling proto and wire paths contribute to Cargo's crate metadata even when
# rustc remaps embedded paths. Use the same fresh absolute path for every build.
src=/private/tmp/noir-indexer-v030-musl
mkdir -m 700 "$src"
trap 'mv "$src" "$dest/compiled-source"' EXIT
cp -R "$input/shim" "$input/proto" "$input/wire" "$src/"
export SOURCE_DATE_EPOCH=1 CARGO_INCREMENTAL=0 CARGO_TARGET_DIR="$dest/target"
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=x86_64-linux-musl-gcc
export CC_x86_64_unknown_linux_musl=x86_64-linux-musl-gcc AR_x86_64_unknown_linux_musl=x86_64-linux-musl-ar
export CFLAGS_x86_64_unknown_linux_musl="-ffile-prefix-map=$src=/src -ffile-prefix-map=$CARGO_HOME=/cargo -ffile-prefix-map=$dest=/out"
export RUSTFLAGS="-C codegen-units=1 -C link-arg=-Wl,--build-id=none --remap-path-prefix=$src=/src --remap-path-prefix=$CARGO_HOME=/cargo --remap-path-prefix=$dest=/out"
cargo +1.96.0 build -j 5 --manifest-path "$src/shim/Cargo.toml" --release --frozen --target x86_64-unknown-linux-musl --bin zero-indexer-shim
cp "$dest/target/x86_64-unknown-linux-musl/release/zero-indexer-shim" "$dest/shim"
