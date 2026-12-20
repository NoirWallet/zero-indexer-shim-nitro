#!/bin/bash
# Install on a separate Nitro host. An existing noir-shim installation is never a target.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
base=/opt/noir-nitro
unit=noir-nitro.service
digest() {
    if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi
}
action=${1:-plan}
if [[ $action != rollback ]]; then
    dir=$(cd "${2:?build directory}" && pwd)
    (cd "$here" && python3 -B -m scripts.check_routes "$dir" >/dev/null)
    stage=$(jq -er .stage "$dir/config.json")
    [[ $stage == test || $stage == production ]] || { echo 'requires a reviewed test or production release' >&2; exit 1; }
    if [[ ! -f $dir/release.json ]] || ! jq -e '.profile == "stagex"' "$dir/inputs.json" >/dev/null; then
        echo 'Unreleased candidate. Deployment requires the reviewed StageX build and release.json.' >&2
        exit 1
    fi
    id=$(digest "$dir/candidate.eif" | cut -d' ' -f1)
    jq -e --arg id "$id" --slurpfile b "$dir/release.json" --slurpfile c "$dir/config.json" --slurpfile i "$dir/inputs.json" '
        .sha256["candidate.eif"] == $id and .configuration == $c[0] and .pcrs == $b[0].pcrs and
        ($b[0].sourceUrl | startswith("https://")) and ($b[0].commit | test("^[0-9a-f]{40}$")) and
        $b[0].commit == $i[0].deploymentCommit and $i[0].profile == "stagex"' "$dir/measurements.json" >/dev/null
    [[ $(digest "$dir/gvproxy" | cut -d' ' -f1) == "$(jq -er .sha256.gvproxy "$dir/measurements.json")" ]] || exit 2
    "$here/scripts/describe.sh" "$dir/candidate.eif" | jq -e --slurpfile r "$dir/release.json" '
          .CheckCRC and (.Measurements | {PCR0,PCR1,PCR2}) == $r[0].pcrs' >/dev/null
    echo "candidate $id ($stage)"
    if [[ $action == plan ]]; then exit 0; fi
    [[ $action == activate && ${3:-} == --apply && ${4:-} == "$id" ]] || exit 2
    [[ ${5:-} =~ ^[1-9][0-9]*$ && ${6:-} =~ ^[1-9][0-9]*$ ]] || exit 2
else
    [[ ${2:-} == --apply ]] || exit 2
fi
[[ $EUID == 0 && $(uname -m) == x86_64 ]] || exit 2
if [[ -e /opt/zero-indexer/shim-production.eif || -f /usr/local/sbin/noir-enclave-start.sh ]] ||
   systemctl cat noir-shim.service >/dev/null 2>&1; then
    echo 'legacy host protected' >&2
    exit 1
fi
install -d -m 0750 "$base" "$base/releases"
exec 9>"$base/deploy.lock"
flock -n 9
switch_to() {
    ln -s "$1" "$base/next-$$"
    mv -Tf "$base/next-$$" "$base/current"
}
if [[ $action == rollback ]]; then
    test -L "$base/current"
    systemctl stop "$unit"
    if [[ -L $base/previous ]]; then
        target=$(readlink "$base/previous")
        (cd "$target" && sha256sum --check --strict SHA256SUMS)
        switch_to "$target"
        unlink "$base/previous"
        systemctl start "$unit"
    else
        systemctl disable "$unit"
        echo 'First installation stopped. Restore traffic to the retained host.'
    fi
    exit 0
fi
dest="$base/releases/$id"
if [[ -L $base/current && $(readlink "$base/current") == "$dest" ]]; then
    echo 'already selected, no restart'; exit 0
fi
if [[ ! -L $base/current ]]; then
    nitro-cli describe-enclaves | jq -e 'length == 0' >/dev/null
    if systemctl cat "$unit" >/dev/null 2>&1; then exit 1; fi
fi
mkdir -m 0750 "$dest"
install -m 0500 "$dir/gvproxy" "$here/deploy/host.sh" "$dest/"
install -m 0400 "$dir"/{candidate.eif,release.json,config.json,measurements.json,inputs.json} "$dest/"
printf '{"cpus":%d,"memoryMiB":%d}\n' "$5" "$6" > "$dest/resources.json"
(cd "$dest" && sha256sum candidate.eif gvproxy host.sh ./*.json >SHA256SUMS)
[[ $(sha256sum "$dest/candidate.eif" | cut -d' ' -f1) == "$id" ]] || exit 2
if [[ -L $base/current ]]; then
    systemctl stop "$unit"
    ln -sfn "$(readlink "$base/current")" "$base/previous"
fi
install -m 0644 "$here/deploy/$unit" "/etc/systemd/system/$unit"
switch_to "$dest"
systemctl daemon-reload
systemctl enable --now "$unit"
