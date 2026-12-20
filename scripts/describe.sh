#!/bin/bash
# The Docker fallback never mounts a Nitro device or a writable host directory.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
dir=$(cd "$(dirname "$1")" && pwd)
file=$(basename "$1")
if command -v nitro-cli >/dev/null; then
    [[ $(nitro-cli --version) == "Nitro CLI 1.5.4" ]] || exit 2
    exec nitro-cli describe-eif --eif-path "$dir/$file"
fi
bin=$root/.work/awsbin/usr/bin
test -f "$bin/nitro-cli" || { echo 'Install nitro-cli 1.5.4 or run scripts/get-cli.sh' >&2; exit 1; }
echo "3b3cc0ec68ce77f20ac2df32a9659f96a59dc30f6a694325bd649922f0ff0013  $bin/nitro-cli" | shasum -a 256 -c - >&2
exec docker run --rm --tmpfs /var/log/nitro_enclaves --network none --platform linux/amd64 -v "$bin:/aws:ro" -v "$dir:/img:ro" \
  amazonlinux@sha256:420626b3a88df1e5f87b9edb925aabe5ba35d1637b7ada340221f84895b61586 \
  /aws/nitro-cli describe-eif --eif-path "/img/$file"
