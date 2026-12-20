#!/bin/bash
# Dedicated candidate host only. No termination by name, pattern or --all.
set -euo pipefail
umask 077
run=/run/noir-nitro
socket=$run/gv.sock
id=''
pid=''
cleanup() {
    if [[ -n $id ]]; then nitro-cli terminate-enclave --enclave-id "$id" >/dev/null || true; fi
    if [[ -n $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" || true; fi
}
trap cleanup EXIT
trap 'exit 0' TERM INT
sha256sum --check --strict SHA256SUMS >/dev/null
nitro-cli describe-enclaves | jq -e 'length == 0' >/dev/null
openssl rand -base64 36 | tr '+/' '-_' > "$run/token"
./gvproxy -listen vsock://:1024 -services "unix://$socket" -api-token-file "$run/token" -ssh-port -1 >/dev/null 2>&1 &
pid=$!
for i in {1..60}; do
    kill -0 "$pid"
    if [[ -S $socket ]]; then break; fi
    sleep 0.25
done
curl -q --noproxy '*' -fsS --max-time 5 --unix-socket "$socket" --header 'Content-Type: application/json' \
    --data '{"local":"0.0.0.0:443","remote":"192.168.127.2:8080"}' http://localhost/services/forwarder/expose >/dev/null
nitro-cli run-enclave --eif-path candidate.eif --enclave-name noir-nitro --enclave-cid 16 \
    --cpu-count "$(jq -er .cpus resources.json)" --memory "$(jq -er .memoryMiB resources.json)" > "$run/launch.json"
id=$(jq -er '.EnclaveID | select(type=="string" and length>0)' "$run/launch.json")
check_running() {
    nitro-cli describe-enclaves | jq -e --arg id "$id" --slurpfile r release.json '
      any(.[]; .EnclaveID == $id and .EnclaveCID == 16 and .Flags == "NONE" and .State == "RUNNING" and
        (.Measurements | {PCR0,PCR1,PCR2}) == $r[0].pcrs)' >/dev/null
}
for i in {1..30}; do
    if check_running; then break; fi
    sleep 1
done
while :; do
    check_running
    kill -0 "$pid"
    sleep 10 &
    wait $!
done
