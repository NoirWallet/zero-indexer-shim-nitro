#!/bin/bash
# Step 2, run on the operator's Mac. No sudo, no activation, no overwrites.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -eq 0 ]]; then
    echo 'Usage: bash scripts/upload_candidate.sh [-i key.pem] ec2-user@host' >&2
    exit 2
fi
image=out/production-candidate/a/candidate.eif
pin=96abdd1e9d7cebc73abb3c6799118bfec363b8b057b53126354c132af58594e1
echo "$pin  $image" | shasum -a 256 -c -
ssh -T "$@" "EXPECTED=$pin; "'set -eu
    systemctl is-active --quiet noir-shim.service
    test "$(id -un)" = ec2-user
    cd /home/ec2-user
    umask 077
    dest=noir-candidate-96abdd1e9d7c.eif
    tmp=$(mktemp .noir-upload.XXXXXXXX)
    trap "rm -f -- $tmp" EXIT
    cat > "$tmp"
    echo "$EXPECTED  $tmp" | sha256sum -c - >/dev/null
    if test -L "$dest"; then exit 1; fi
    if test -e "$dest"; then
        test -f "$dest"
        echo "$EXPECTED  $dest" | sha256sum -c - >/dev/null
    else
        ln -T -- "$tmp" "$dest"
    fi
    echo "UPLOAD_OK $dest"
' < "$image"
