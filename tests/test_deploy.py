"""Run a relocated copy of the host-side shell with stub services, never use systemd."""
import hashlib
import json
import os
from pathlib import Path
from build.eif import archive, pack, settings
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Deploy(unittest.TestCase):
    def test_upgrade_rollback_and_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            d=Path(directory)
            base=d/'opt/noir-nitro'
            unit=d/'etc/systemd/system'
            unit.mkdir(parents=True)
            for name in ('scripts','deploy','build'):
                (d/name).mkdir()
            for name in ('deploy/host.sh','deploy/noir-nitro.service','build/eif.py',
                         'scripts/check_routes.py','scripts/inspect_routes.py'):
                shutil.copy(ROOT/name,d/name)
            code=(ROOT/'scripts/deploy.sh').read_text().replace('[[ $EUID == 0 && $(uname -m) == x86_64 ]]','true')
            for prefix in ['/opt/', '/usr/local/', '/etc/systemd/']:
                code=code.replace(prefix,str(d)+prefix)
            code=code.replace('mv -Tf','mv -f')
            # macOS mv follows a symlink to a directory unless -h is supplied.
            if os.uname().sysname=='Darwin':
                code=code.replace('mv -f','mv -hf')
            (d/'scripts/deploy.sh').write_text(code)
            def stub(name, body):
                (d/name).write_text('#!/bin/bash\n'+body+'\n')
                (d/name).chmod(0o700)
            stub('systemctl','if [[ $1 == cat ]]; then exit 1; fi; echo "$*" >> events')
            stub('flock','exit 0')
            stub('nitro-cli',"echo '[]'")
            stub('scripts/describe.sh','cat desc.json')
            def run(*args,ok=True):
                proc=subprocess.run(['bash','scripts/deploy.sh',*args],cwd=d,
                    env={**os.environ,'PATH':str(d)+':'+os.environ['PATH']},capture_output=True,text=True)
                self.assertEqual(proc.returncode==0,ok,proc.stderr)
            def write(name,obj):
                (d/name).write_text(json.dumps(obj))
            def fixture(name):
                bundle=d/name
                bundle.mkdir()
                (bundle/'gvproxy').write_bytes(b'proxy')
                cfg=dict(domain='lab.example.com',hub='10.0.0.10:443',backend='10.0.0.20:443',
                         stage='test',hubTls='hub.example.com',backendTls='back.example.com')
                env=settings(cfg)
                ramdisk=archive(['rootfs'],{'rootfs/shim.env':(0o400,env),'rootfs/shim':(0o755,name.encode())})
                image=pack([(3,b'init'),(3,ramdisk)])
                (bundle/'candidate.eif').write_bytes(image)
                dig=hashlib.sha256(image).hexdigest()
                pcrs={f'PCR{i}':str(i+1)*96 for i in range(3)}
                write('desc.json',dict(CheckCRC=True,Measurements=pcrs))
                write(bundle/'config.json',cfg)
                write(bundle/'release.json',dict(sourceUrl='https://example.com/test',commit='a'*40,pcrs=pcrs))
                write(bundle/'measurements.json',dict(sha256={'candidate.eif':dig,'gvproxy':hashlib.sha256(b'proxy').hexdigest(),
                     'shim':hashlib.sha256(name.encode()).hexdigest(),'shim.env':hashlib.sha256(env).hexdigest()},
                     configuration=cfg,pcrs=pcrs))
                write(bundle/'inputs.json',dict(deploymentCommit='a'*40,profile='stagex'))
                return dig
            a,b=fixture('a'),fixture('b')
            run('plan','a')
            run('activate','a','--apply',b,'2','1024',ok=False)
            self.assertFalse(base.exists())
            legacy=d/'opt/zero-indexer/shim-production.eif'
            legacy.parent.mkdir(parents=True)
            legacy.write_text('untouched')
            run('activate','a','--apply',a,'2','1024',ok=False)
            self.assertEqual(legacy.read_text(),'untouched')
            legacy.unlink()
            run('activate','a','--apply',a,'2','1024')
            run('activate','b','--apply',b,'2','1024')
            self.assertEqual((base/'current').resolve().name,b)
            run('rollback',ok=False)
            run('rollback','--apply')
            self.assertEqual((base/'current').resolve().name,a)
            self.assertTrue((base/'releases'/b/'release.json').exists())
            self.assertNotIn('noir-shim.service',(d/'events').read_text())

    def test_live_guard(self):
        with tempfile.TemporaryDirectory() as temp:
            for cmd in ('curl','openssl','node'):
                stub=Path(temp)/cmd
                stub.write_text('#!/bin/bash\nexit 99\n')
                stub.chmod(0o700)
            p=subprocess.run(['bash',str(ROOT/'scripts/accept.sh'),'missing'],
                         env={**os.environ,'PATH':temp+':'+os.environ['PATH'],'SHIM_TEST_HOST':'tee.zknoir.com'})
            self.assertEqual(p.returncode,2)
