"""Synthetic Git build receipts exercise publication gates without AWS, network or a push."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class Release(unittest.TestCase):
    def test_release_gates(self):
        with tempfile.TemporaryDirectory() as directory:
            d=Path(directory)
            (d/'scripts').mkdir()
            shutil.copy(ROOT/'scripts/release.sh',d/'scripts')
            for name,body in [('check-upstream.sh','exit 0'),('reproduce.sh','''
set -eu
mkdir -p "$2/a"
jq -n --arg commit "$(git rev-parse HEAD)" '{deploymentCommit:$commit,identicalBytes:true,pcrs:{PCR0:("a"*96),PCR1:("b"*96),PCR2:("c"*96)}}' > "$2/comparison.json"
''')]:
                p=d/'scripts'/name
                p.write_text('#!/bin/bash\n'+body+'\n')
                p.chmod(0o700)
            (d/'config.json').write_text('{"stage":"test"}')
            (d/'.gitignore').write_text('out/\n')
            env={**os.environ,'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1'}
            def git(*args):
                return subprocess.check_output(['git',*args],cwd=d,env=env,text=True).strip()
            git('init','-q')
            git('add','.')
            git('-c','user.name=Fixture','-c','user.email=test@example.invalid','commit','-qm','fixture')
            def release(url):
                return subprocess.run(['bash','scripts/release.sh','config.json',url],cwd=d,env=env).returncode
            self.assertNotEqual(release('http://unsafe.invalid/repo'),0)
            url='https://example.invalid/repo'
            (d/'dirty').touch()
            self.assertNotEqual(release(url),0)
            (d/'dirty').unlink()
            self.assertEqual(release(url),0)
            result=json.loads((d/'out/release/release.json').read_text())
            self.assertEqual(result['commit'],git('rev-parse','HEAD'))
            self.assertEqual(result['sourceUrl'],url)
            self.assertEqual(len(result['pcrs']),3)
