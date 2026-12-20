#!/bin/bash
# Repack the exact same measured components with one lab address changed.
set -euo pipefail
cd "$(dirname "$0")/.."
d=${1:?candidate directory}
[[ $(jq -r .stage "$d/config.json") == lab ]] || exit 2
tmp=$(mktemp -d "$PWD/.work/config-test.XXXXXX")
"$PWD/scripts/describe.sh" "$d/candidate.eif" >"$tmp/original.json"
python3 - "$d" "$tmp" <<'PY'
import json,sys,struct
from pathlib import Path
from build.eif import pack,settings
d,tmp=map(Path,sys.argv[1:])
raw=(d/'candidate.eif').read_bytes()
cfg=json.loads((d/'config.json').read_text())
sections=[]
for offset in struct.unpack_from('>5Q',raw,28):
    t,flags,size=struct.unpack_from('>HHQ',raw,offset)
    sections.append((t,raw[offset+12:offset+12+size]))
if pack(sections)!=raw:
    raise SystemExit('unexpected EIF format')
env=settings(cfg)
new=settings({**cfg,'hub':'192.0.2.99:443'})
if len(env)!=len(new) or env==new or sections[-1][1].count(env)!=1:
    raise SystemExit('expected stock lab configuration')
sections[-1]=(3,sections[-1][1].replace(env,new))
(tmp/'changed.eif').write_bytes(pack(sections))
PY
scripts/describe.sh "$tmp/changed.eif" > "$tmp/changed.json"
jq -e --slurpfile a "$tmp/original.json" '.CheckCRC and $a[0].CheckCRC and
    .Measurements.PCR1==$a[0].Measurements.PCR1 and
    .Measurements.PCR0!=$a[0].Measurements.PCR0 and
    .Measurements.PCR2!=$a[0].Measurements.PCR2' "$tmp/changed.json" >/dev/null
cat "$tmp/changed.json"
