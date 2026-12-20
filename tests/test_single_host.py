import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import single_host_preflight as host


class SingleHost(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.eif = self.path/'original.eif'
        self.eif.write_bytes(b'old')
        self.sha = hashlib.sha256(b'old').hexdigest()
        script = self.path/'startup'
        self.pcrs = {f'PCR{i}': str(i+1)*96 for i in range(3)}
        script.write_text('EXPECTED='+self.sha+'\n'+self.pcrs['PCR0']+'\n')
        self.old = dict(EnclaveName='shim-production',EnclaveCID=16,NumberOfCPUs=1,
                        MemoryMiB=2048,State='RUNNING',Flags='NONE')
        self.expected = dict(enclave=self.old,runtimeAndFileMeasurements=self.pcrs,
                             startupExpectedSha256=self.sha,candidateBytes=3,
                             sha256=hashlib.sha256(b'new').hexdigest(),pcrs=self.pcrs)
        for field, value in [('LIVE',self.eif), ('START',script)]:
            replacement = patch.object(host,field,value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_no_changes_or_sensitive_output(self):
        def commands(*args):
            if args[:2] == ('systemctl','show'):
                if args[2] == host.HEALTH:
                    return 'ActiveState=inactive\nResult=success\nExecStart=secret restart /healthz'
                return 'ActiveState=active\nTriggers=noir-shim-health.service\nExecStart=secret'
            if args == ('nitro-cli','--version'):
                return 'Nitro CLI 1.5.3'
            self.assertEqual(args,('nitro-cli','describe-enclaves'))
            return json.dumps([{**self.old,'Measurements':self.pcrs,'EnclaveID':'secret'}])
        with patch.object(host,'query',side_effect=commands), patch.object(
                host,'proxy_mapping',return_value='guest_192.168.127.2_8080'):
            report = host.preflight(self.expected)
            self.assertEqual(report['review'],[])
            self.assertEqual(report['action'],'STOP_AND_REVIEW')
            self.assertNotIn('secret',json.dumps(report))
            self.assertTrue(report['healthHints']['restartOrStopMentioned'])
            self.assertEqual(self.eif.read_bytes(),b'old')
            self.eif.write_bytes(b'invalid')
            self.assertIn('production_identity_changed',host.preflight(self.expected)['review'])

    def test_unknown_and_conflicting_forwarding(self):
        rule = dict(local='0.0.0.0:443',remote='192.168.127.2:8080',protocol='tcp')
        self.assertEqual(host.forward_status([rule]),'guest_192.168.127.2_8080')
        for rules in [[],None,[rule,rule],[{**rule,'remote':'192.168.127.2:443'}],
                      [{**rule,'protocol':'udp'}]]:
            self.assertNotEqual(host.forward_status(rules),'guest_192.168.127.2_8080')

    def test_offline_candidate_checks_pin_before_cli(self):
        new = self.path/'candidate.eif'
        new.write_bytes(b'new')
        description = dict(EifVersion=4,CheckCRC=True,IsSigned=False,Measurements=self.pcrs)
        with patch.object(host,'query',return_value=json.dumps(description)) as cmd:
            with self.assertRaises(ValueError):
                host.candidate(self.eif,self.expected)
            cmd.assert_not_called()
            self.assertTrue(host.candidate(new,self.expected)['filePcrsMatch'])
            cmd.assert_called_once_with('nitro-cli','describe-eif','--eif-path',str(new))
            cmd.return_value = json.dumps({**description,'CheckCRC':False})
            with self.assertRaises(ValueError):
                host.candidate(new,self.expected)
            cmd.return_value = json.dumps({**description,'Measurements':{**self.pcrs,'PCR2':'f'*96}})
            with self.assertRaises(ValueError):
                host.candidate(new,self.expected)

    @patch.object(host.time, 'sleep')
    def test_inflight_health_waits_for_exit(self, sleep):
        starting = dict(ActiveState='activating', SubState='start', Result='success')
        complete = dict(ActiveState='inactive', SubState='dead', Result='success',
                        ExecMainCode='1', ExecMainStatus='0', ExecMainExitTimestampMonotonic='10')
        timer = {'ActiveState':'active'}
        with patch.object(host,'unit',side_effect=[starting,complete,timer]):
            result = host.health_report()
        self.assertTrue(result['completedSuccessfully'])
        self.assertTrue(result['timerActive'])
        sleep.assert_called_once_with(1)
        for item in [starting, dict(complete,ExecMainStatus='1'), dict(complete,Result='failed'),
                     dict(complete,ExecMainExitTimestampMonotonic='0')]:
            with patch.object(host,'unit',return_value=item):
                self.assertFalse(host.health_report()['completedSuccessfully'])
        self.assertEqual(sleep.call_count,16)

    def test_upload_to_fake_ssh_never_replaces_another_image(self):
        import os
        import subprocess
        folder = self.path
        (folder/'scripts').mkdir()
        (folder/'home').mkdir()
        image = folder/'out/production-candidate/a/candidate.eif'
        image.parent.mkdir(parents=True)
        image.write_bytes(b'new')
        source = Path(__file__).resolve().parents[1]/'scripts/upload_candidate.sh'
        script = folder/'scripts/upload_candidate.sh'
        script.write_text(source.read_text().replace(
            '96abdd1e9d7cebc73abb3c6799118bfec363b8b057b53126354c132af58594e1',self.expected['sha256']))
        def stub(name, body):
            path = folder/name
            path.write_text('#!/bin/bash\n'+body+'\n')
            path.chmod(0o700)
        stub('ssh', """set -eu
test "$1" = -T
test "$2" = ec2-user@fixture
test "$#" = 3
command_text=$(printf '%s' "$3" | sed 's@cd /home/ec2-user@cd home@')
exec bash -c "$command_text" """)
        stub('id','echo ec2-user')
        stub('systemctl','test "$*" = "is-active --quiet noir-shim.service"')
        stub('ln','test "$1" = -T && /bin/ln "$3" "$4"')
        env = {**os.environ,'PATH':str(folder)+':'+os.environ['PATH']}
        def upload():
            return subprocess.run(['bash',str(script),'ec2-user@fixture'],
                                  capture_output=True,text=True,env=env)
        dest = folder/'home/noir-candidate-96abdd1e9d7c.eif'
        self.assertIn('UPLOAD_OK',upload().stdout)
        self.assertEqual(dest.read_bytes(),b'new')
        self.assertEqual(upload().returncode,0)
        dest.write_bytes(b'existing')
        self.assertNotEqual(upload().returncode,0)
        self.assertEqual(dest.read_bytes(),b'existing')
        self.assertEqual(list(dest.parent.iterdir()),[dest])
