#!/bin/bash
# Read-only summary. Never print complete unit files, arguments or environment.
set -euo pipefail
nitro-cli describe-enclaves | jq '[.[] | {State,Flags,NumberOfCPUs,MemoryMiB,Measurements}]'
if [[ -f /opt/zero-indexer/shim-production.eif ]]; then
    nitro-cli describe-eif --eif-path /opt/zero-indexer/shim-production.eif |
        jq '{EifVersion,CheckCRC,IsSigned,Measurements}'
fi
systemctl show noir-shim.service noir-shim-health.service noir-shim-health.timer \
  -p Id -p LoadState -p ActiveState -p UnitFileState
for file in /usr/local/sbin/noir-enclave-start.sh /opt/zero-indexer/shim-production.eif; do
  if [[ -f $file ]]; then sha256sum "$file"; fi
done
