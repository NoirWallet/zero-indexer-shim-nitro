#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset NODE_TLS_REJECT_UNAUTHORIZED NODE_OPTIONS
commit=cb8c4b9a3a525be1d5e435825b331660eefeda41
server=.work/zecblock/server
mkdir -p "$server/lib" "$server/vendor"
file=lib/attestation-verifier.mjs
if [[ ! -f $server/$file ]]; then
    curl -fsSL "https://raw.githubusercontent.com/Kenbak/zecblock/$commit/server/$file" -o "$server/$file"
fi
cp verifier/package.json "$server/"
cp -R verifier/vendor/tee-attestation-js "$server/vendor/"
(cd "$server" && shasum -a 256 -c - >&2 <<'HASHES'
a25a65c36faf3a7e45fda0b27ae7e2d6c89ee6a7aae7cfe3593b0f341b49b9d7  lib/attestation-verifier.mjs
07f14441b4a569bdc7d0c01736433e44b37343f3ff1dc4869c6577c69e6b0e0e  vendor/tee-attestation-js/src/lib/cbor.js
cbce7cb1765b1cd5f9e5ee75be72c34d16fb49da9fe5e9d8ca2cea7cc1783190  vendor/tee-attestation-js/src/lib/x509.js
af42dfdb7c975da1ac1893ff12faa44ef60c6ff2f3ff5053de3f7afcf04176c8  vendor/tee-attestation-js/src/tee/nitro.js
HASHES
)
if [[ ${1:-} == --offline-tests ]]; then exec node --test tests/verifier.test.mjs; fi
if [[ ${1:-} == --trial-preflight || ${1:-} == --trial ]]; then exec node scripts/check_trial.mjs "$1"; fi
exec node verifier/zecblock.mjs "$@"
