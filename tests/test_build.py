import hashlib
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from build import eif
from scripts.compare import compare

ROOT = Path(__file__).resolve().parents[1]
LAB = json.loads((ROOT/'config/lab.json').read_text())


class Build(unittest.TestCase):
    def test_measured_settings(self):
        env = eif.settings(LAB)
        for phrase in (b'REQUIRE_DIVERSION=true', b'BROADCAST_ONLY=true', b'CAUTION_ATTESTATION=false',
                       b'NITRO_ATTESTATION=true', b'DIAG=false', b'TLS_PRODUCTION=false'):
            self.assertIn(phrase, env)
        for change in [dict(hub=''), dict(domain='tee.zknoir.com'), dict(extra='x'),
                       dict(hubTls='name.invalid\nZIS_REQUIRE_DIVERSION=false'),dict(backend='1.2.3.4:70000')]:
            with self.assertRaises(ValueError):
                eif.settings({**LAB, **change})
        with self.assertRaises(ValueError):
            eif.settings(json.loads((ROOT/'config/production.example.json').read_text()))
        test = dict(domain='lab.example.com',hub='10.0.0.10:443',backend='10.0.0.20:443',
                    stage='test',hubTls='hub.example.com',backendTls='back.example.com')
        self.assertIn(b'TLS_PRODUCTION=true',eif.settings(test))
        self.assertIn(b'TLS_PRODUCTION=false',eif.settings({**test,'stage':'staging'}))
        self.assertIn(b'TLS_DOMAIN=tee.zknoir.com',eif.settings({**test,'stage':'production','domain':eif.PRODUCTION}))

    def test_determinism_and_measured_change(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for f in ('bzImage','nsm.ko','init','cmdline','launch','shim','gvforwarder','gvproxy'):
                (base/f).write_bytes(b'\x7fELF\x02\x01'+bytes(12)+b'\x3e\x00'+f.encode())
            def build(name, cfg):
                (base/'cfg').write_text(json.dumps(cfg))
                out=base/name
                eif.build(base,base,base/'cfg',out)
                raw=(out/'candidate.eif').read_bytes()
                self.assertEqual(zlib.crc32(raw[:544]+raw[548:]),struct.unpack('>I',raw[544:548])[0])
                self.assertIn(eif.settings(cfg),raw)
                self.assertEqual(raw[:4],b'.eif')
                p=json.loads((out/'measurements.json').read_text())['pcrs']
                for file in ('shim','gvproxy'):
                    (out/file).write_bytes((base/file).read_bytes())
                (out/'describe.json').write_text(json.dumps({'CheckCRC':True,'Measurements':p}))
                (out/'inputs.json').write_text('{"deploymentCommit":null}')
                return p
            old=build('a',LAB)
            self.assertEqual(old,build('b',dict(reversed(list(LAB.items())))))
            self.assertTrue(compare(base/'a',base/'b')['identicalBytes'])
            new=build('c',{**LAB,'hub':'192.0.2.99:443'})
            self.assertEqual(old['PCR1'],new['PCR1'])
            for k in ['PCR0','PCR2']:
                self.assertNotEqual(old[k],new[k])
            with self.assertRaisesRegex(ValueError,'PCR mismatch'):
                compare(base/'a',base/'c')
            (base/'b'/'candidate.eif').write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError,'digest mismatch'):
                compare(base/'a',base/'b')
