#!/bin/bash
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
host=${SHIM_TEST_HOST:?set an authorized isolated hostname}
[[ $host =~ ^[a-z0-9][a-z0-9.-]*[a-z0-9]$ && $host != tee.zknoir.com && $host != *.invalid ]] || exit 2
url="https://$host/attestation"
baseline=${1:?authenticated release.json}
for version in 1.1 2; do
    n=$(openssl rand -base64 32)
    result=$(curl -q --noproxy '*' --ipv4 --max-time 15 --max-filesize 65536 --silent --show-error \
        --tlsv1.3 --http"$version" -H 'Content-Type: application/json' --data-binary "{\"nonce\":\"$n\"}" \
        --output /dev/null --write-out '%{http_version} %{response_code}' "$url")
    [[ "$result" == "$version 200" ]] || { echo "protocol/status mismatch $result" >&2; exit 1; }
done
unset NODE_OPTIONS NODE_TLS_REJECT_UNAUTHORIZED
node "$dir/../tests/live.mjs" "$url" "$baseline"
"$dir/verify.sh" --url "$url" --baseline "$baseline" --json
"$dir/zecblock.sh" "$url" "$baseline"
