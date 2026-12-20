"""Cross-check vendor measurements, then record build inputs outside the EIF."""
import json
from pathlib import Path
import re
import sys
import subprocess
from eif import sha

out = Path(sys.argv[1])
profile, upstream, nitro, gvisor, recipe = sys.argv[2:]
root = Path(__file__).resolve().parents[1]
desc = json.loads((out/'describe.json').read_text())
measure = json.loads((out/'measurements.json').read_text())
if desc['CheckCRC'] is not True or desc['EifVersion'] != 4 or desc['IsSigned']:
    raise SystemExit('unexpected EIF')
for i in range(3):
    k = f'PCR{i}'
    val = desc['Measurements'][k]
    if not re.fullmatch('[a-f0-9]{96}', val) or int(val, 16) == 0 or val != measure['pcrs'][k]:
        raise SystemExit(f'bad {k}')
sources = ['build/Cargo.lock','build/launch.go','build/eif.py','build/network.sh','build/direct.py',
           'build/musl.sh','scripts/build.sh','scripts/sources.sh','patches/noir.patch',
           'shim/src/attestation.rs','shim/src/attestation_tls_test.rs','tests/loopback.cjs']
commit = None
git = ['git', '-C', str(root)]
if (root/'.git').exists():
    if not subprocess.check_output(git+['status','--porcelain']):
        commit = subprocess.check_output(git+['rev-parse','HEAD'], text=True).strip()
record = dict(profile=profile, upstream=upstream, nitroCli='1.5.4', blobsCommit=nitro,
              gvisorCommit=gvisor, deploymentCommit=commit, rust='1.96.0', go='1.26.2',
              recipe=sha(Path(recipe)), inputs={name:sha(root/name) for name in sources},
              configHash=sha(out/'config.json'),
              builder=('macOS arm64, musl-cross GCC 9.2.0' if profile=='mac-cross' else
                       re.search(r'FROM (stagex/pallet-rust:\S+)',Path(recipe).read_text())[1]))
(out/'inputs.json').write_text(json.dumps(record,indent=2,sort_keys=True)+'\n')
print(json.dumps(measure,indent=2))
