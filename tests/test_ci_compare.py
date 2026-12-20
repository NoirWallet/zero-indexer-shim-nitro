"""Exercise the comparison job with tiny local EIFs and mocked CLI reports."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from build.eif import archive, pack, settings, sha
from build.provenance import INPUTS
from scripts import ci_compare as ci


class ArtifactReview(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.commit = 'a'*40
        self.a = self.root/'out/check/a'
        self.b = self.root/'out/check/b'
        self.a.mkdir(parents=True)
        for path in (*INPUTS, ci.CONFIG):
            (self.root/path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ci.ROOT/path, self.root/path)
        shutil.copyfile(self.root/ci.CONFIG, self.a/'config.json')
        config = json.loads((self.a/'config.json').read_text())
        env = settings(config)
        (self.a/'shim.env').write_bytes(env)
        (self.a/'shim').write_bytes(b'test shim')
        (self.a/'gvproxy').write_bytes(b'test proxy')
        app = archive(['rootfs'], {'rootfs/shim':(0o755,b'test shim'), 'rootfs/shim.env':(0o400,env)})
        self.image = pack([(1,b'kernel'), (2,b'cmd'), (5,b'{}'), (3,b'init'), (3,app)])
        (self.a/'candidate.eif').write_bytes(self.image)
        self.pcrs = ci.measurements(self.image)
        hashes = {k:sha(self.a/k) for k in ['candidate.eif','shim','gvproxy','shim.env']}
        self.write('inputs.json', dict(deploymentCommit=self.commit, profile='stagex',
                   nitroCli='1.5.4', inputs={k:sha(self.root/k) for k in INPUTS},
                   configHash=sha(self.root/ci.CONFIG)))
        self.write('describe.json', dict(CheckCRC=True, EifVersion=4, IsSigned=False, Measurements=self.pcrs))
        self.write('measurements.json', dict(pcrs=self.pcrs, configuration=config, sha256=hashes))
        shutil.copytree(self.a,self.b)

    def write(self, name, data):
        (self.a/name).write_text(json.dumps(data))

    def review(self):
        return ci.review(self.a.parent,self.root,self.commit,'stagex')

    def test_two_copies_and_untrusted_baseline(self):
        self.assertTrue(self.review()['identicalBytes'])
        with patch.object(ci,'ROOT',self.root), patch.object(ci.subprocess,'check_output',
                side_effect=[self.commit+'\n','']), patch.dict(os.environ,
                GITHUB_REPOSITORY='example/repro', GITHUB_REF='refs/heads/main',
                GITHUB_SHA=self.commit, GITHUB_STEP_SUMMARY=str(self.root/'summary')), redirect_stdout(StringIO()) as stdout:
            ci.main()
        annotation = stdout.getvalue().splitlines()[0]
        prefix = '::notice title=Unsigned StageX comparison::'
        self.assertTrue(annotation.startswith(prefix))
        self.assertEqual(dict(field.split('=') for field in annotation[len(prefix):].split()),
                         dict(commit=self.commit, eifSha256=sha(self.a/'candidate.eif'), **self.pcrs))
        out = self.root/'out/review'
        data = json.loads((out/'unsigned-baseline.json').read_text())
        self.assertEqual(data,dict(commit=self.commit,sourceUrl='https://github.com/example/repro',pcrs=self.pcrs))
        self.assertIn(self.commit,(self.root/'summary').read_text())
        self.assertFalse((out/'release.json').exists())

    def test_checkout_mismatch_rejected(self):
        with self.assertRaisesRegex(ValueError,'commit'):
            ci.review(self.a.parent,self.root,'b'*40,'stagex')
        with self.assertRaisesRegex(ValueError,'profile'):
            ci.review(self.a.parent,self.root,self.commit,'mac-cross')
        (self.root/'patches/noir.patch').write_text('changed')
        with self.assertRaisesRegex(ValueError,'input hash'):
            self.review()

    def test_bad_config_and_duplicate_false_pcr_claims(self):
        (self.b/'config.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'configuration'):
            self.review()
        shutil.copyfile(self.a/'config.json',self.b/'config.json')
        for folder in (self.a,self.b):
            for name,field in [('describe.json','Measurements'), ('measurements.json','pcrs')]:
                record=json.loads((folder/name).read_text())
                record[field]['PCR2']='f'*96
                (folder/name).write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError,'reported PCRs'):
            self.review()

    def test_bad_container_or_tampered_companion(self):
        for raw in [self.image[:20],self.image+b'x',self.image[:-1],
                    self.image[:544]+b'ABCD'+self.image[548:]]:
            with self.assertRaises(ValueError):
                ci.measurements(raw)
        (self.a/'gvproxy').write_bytes(b'modified')
        with self.assertRaisesRegex(ValueError,'artifact digest'):
            self.review()

    def test_dirty_or_detached_from_workflow_sha(self):
        for status, commit in [(' M build/report.py', self.commit), ('', 'b'*40)]:
            with patch.object(ci,'ROOT',self.root), patch.object(ci.subprocess,'check_output',
                    side_effect=[commit+'\n',status]), patch.dict(os.environ,
                    GITHUB_REF='refs/heads/main',GITHUB_SHA=self.commit):
                with self.assertRaises(SystemExit):
                    ci.main()
                self.assertFalse((self.root/'out/review').exists())
