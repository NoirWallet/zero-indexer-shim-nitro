"""Offline regression checks against the supplied production snapshot."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from build.eif import archive, pack, settings
from scripts.check_routes import check

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / 'config/production.json').read_text())
ORIGINAL = {
    'ZIS_BACKEND': ['199.170.132.107:443'],
    'ZIS_BACKEND_TLS': ['na-jfk.metal.zec.rocks'],
    'ZIS_BROADCAST_ONLY': ['true'],
    'ZIS_CAUTION_ATTESTATION': ['false'],
    'ZIS_DIAG': ['false'],
    'ZIS_HUB': ['100.22.84.100:443'],
    'ZIS_HUB_TLS': ['hub.zcash.caution.co'],
    'ZIS_LISTEN': ['0.0.0.0:8080'],
    'ZIS_REQUIRE_DIVERSION': ['true'],
    'ZIS_TLS_DOMAIN': ['tee.zknoir.com'],
    'ZIS_TLS_PRODUCTION': ['true'],
}


def save_image(folder, env):
    app = archive(['rootfs'], {'rootfs/shim': (0o755, b'shim'),
                               'rootfs/shim.env': (0o400, env)})
    data = pack([(3, b'boot'), (3, app)])
    (folder/'candidate.eif').write_bytes(data)
    (folder/'config.json').write_text(json.dumps(CFG))
    hashes = {k:hashlib.sha256(v).hexdigest() for k,v in
              [('candidate.eif', data), ('shim', b'shim'), ('shim.env', env)]}
    (folder/'measurements.json').write_text(json.dumps({'sha256': hashes, 'configuration': CFG}))


class Production(unittest.TestCase):
    def test_only_native_switch_added(self):
        observed = {'matchesStartupPin':True, 'eifSha256':'a'*64,
                    'staticAssignments':{'rootfs/app/shim.env':dict(ORIGINAL)}}
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            save_image(folder, settings(CFG))
            report = check(folder, observed)
            self.assertEqual(report['staticSettings']['unchanged'], sorted(ORIGINAL))
            self.assertEqual(report['staticSettings']['added'], {'ZIS_NITRO_ATTESTATION':'true'})
            observed['staticAssignments']['rootfs/app/shim.env']['ZIS_HUB_TLS'] = ['other.example']
            with self.assertRaisesRegex(ValueError, 'unexpected difference'):
                check(folder, observed)

    def test_incorrect_guest_port_and_embedded_override_are_refused(self):
        with self.assertRaises(ValueError):
            settings({**CFG, 'listen': '0.0.0.0:443'})
        with tempfile.TemporaryDirectory() as d:
            save_image(Path(d), settings(CFG)+b'ZIS_HUB=127.0.0.1:8080\n')
            with self.assertRaisesRegex(ValueError, 'measured environment'):
                check(Path(d))

    def test_isolated_host_forwarding_and_launch(self):
        # Relocate the runtime directory and replace the socket and system tools.
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            script=(ROOT/'deploy/host.sh').read_text().replace('/run/noir-nitro',d)
            script=script.replace('[[ -S $socket ]]','[[ -f $socket ]]')
            (folder/'host.sh').write_text(script)
            (folder/'resources.json').write_text('{"cpus":1,"memoryMiB":2048}')
            (folder/'release.json').write_text('{"pcrs":{"PCR0":"0","PCR1":"1","PCR2":"2"}}')
            def stub(name, code):
                path=folder/name
                path.write_text('#!/bin/bash\n'+code+'\n')
                path.chmod(0o700)
            stub('gvproxy','echo "$*" > proxy.args; touch gv.sock; exec /bin/sleep 10')
            stub('curl','echo "$*" > curl.args')
            stub('sha256sum','exit 0')
            stub('sleep','if [[ $1 == 10 ]]; then exit 42; fi; /bin/sleep 0.05')
            stub('nitro-cli',"""case "$1" in
  describe-enclaves)
    if [[ -f launch.args ]]; then
      echo '[{"EnclaveID":"mock","EnclaveCID":16,"Flags":"NONE","State":"RUNNING","Measurements":{"PCR0":"0","PCR1":"1","PCR2":"2"}}]'
    else echo '[]'; fi ;;
  run-enclave) echo "$*" > launch.args; echo '{"EnclaveID":"mock"}' ;;
  terminate-enclave) echo "$*" > stop.args ;;
  *) exit 1 ;;
esac""")
            p = subprocess.run(['bash','host.sh'],cwd=d,env={**os.environ,'PATH':d+':'+os.environ['PATH']},
                               capture_output=True,text=True,timeout=8)
            self.assertEqual(p.returncode,42,p.stderr)
            self.assertIn('vsock://:1024',(folder/'proxy.args').read_text())
            self.assertIn('"local":"0.0.0.0:443","remote":"192.168.127.2:8080"',(folder/'curl.args').read_text())
            launch=(folder/'launch.args').read_text()
            self.assertIn('--enclave-cid 16 --cpu-count 1 --memory 2048',launch)
            self.assertNotIn('debug', launch)
            self.assertEqual((folder/'stop.args').read_text().strip(),'terminate-enclave --enclave-id mock')
