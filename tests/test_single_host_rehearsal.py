"""Mocked step 3 -> step 4 continuity, with no real Nitro or systemd operations."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from scripts import single_host_backup as backup
from scripts import single_host_rehearsal as plan


class Rehearsal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        self.root = Path(temp.name)
        for module in (plan,backup):
            for key,path in [('BASE',self.root),('LIVE',self.root/'original.eif'),
                             ('START',self.root/'launcher.sh')]:
                mock=patch.object(module,key,path)
                mock.start()
                self.addCleanup(mock.stop)
        mock=patch.object(plan,'UPLOAD',self.root/'upload.eif')
        mock.start()
        self.addCleanup(mock.stop)
        plan.LIVE.write_bytes(b'old')
        plan.UPLOAD.write_bytes(b'new')
        self.old = dict(EnclaveName='shim-production', EnclaveCID=16, State='RUNNING',
                        Flags='NONE',NumberOfCPUs=1,MemoryMiB=2048)
        self.pcrs = {f'PCR{k}':str(k+1)*96 for k in range(3)}
        self.pins = dict(sha256=plan.digest(plan.UPLOAD),size=3,
                         pcrs={f'PCR{k}':str(k+4)*96 for k in range(3)})
        pin=plan.digest(plan.LIVE)
        plan.START.write_text('EXPECTED='+pin+'\n# '+self.pcrs['PCR0']+'\n')
        for name in backup.UNITS:
            (self.root/name).write_text('fixture')
        self.extra=self.root/'dropin.conf'
        self.extra.write_text('sensitive_dummy')
        self.identity='original'
        self.runtime_checks=0
        self.replace=False
        self.bad_crc=False
        self.commands=[]
        with patch.object(backup,'read',self.mock_command):
            self.receipt=backup.backup(dict(enclave=self.old, runtimeAndFileMeasurements=self.pcrs,
                                            startupExpectedSha256=pin))
        self.directory=Path(self.receipt['backupDir'])
        self.real_query=plan.query
        mock=patch.object(plan,'query',self.mock_command)
        mock.start()
        self.addCleanup(mock.stop)

    def mock_command(self,*args):
        self.commands.append(args[:2])
        if args[:2]==('systemctl','show'):
            name=args[2]
            props=dict(LoadState='loaded',ActiveState='active',UnitFileState='enabled',MainPID='123',
                       Type='oneshot',RemainAfterExit='yes',ExecStart='argv[]='+str(plan.START),
                       ExecStop='argv[]=/usr/bin/env nitro-cli terminate-enclave --enclave-name shim-production',
                       FragmentPath=str(self.root/name),Triggers=plan.HEALTH,Restart='no',
                       DropInPaths=str(self.extra) if name==plan.SHIM else '')
            return '\n'.join(k+'='+v for k,v in props.items())
        if args[:2]==('nitro-cli','describe-enclaves'):
            self.runtime_checks+=1
            eid='other' if self.replace and self.runtime_checks>2 else self.identity
            return json.dumps([dict(self.old, EnclaveID=eid, Measurements=self.pcrs)])
        self.assertEqual(args[:2],('nitro-cli','describe-eif'))
        path=Path(args[-1])
        self.assertNotEqual(path,plan.UPLOAD)
        old=path.read_bytes()==b'old'
        return json.dumps(dict(EifVersion=4, CheckCRC=old or not self.bad_crc, IsSigned=False,
                               Measurements=self.pcrs if old else self.pins['pcrs']))

    def test_rehearsal_stages_private_copy_without_changes(self):
        old_files=json.loads((self.directory/'manifest.json').read_text())['files']
        result=plan.prepare(self.receipt,self.pins)
        self.assertFalse(result['activationAuthorized'])
        self.assertEqual(result['backupFilesMatched'],7)
        self.assertEqual(result['rollbackCasesSimulated'],5)
        self.assertEqual(result['action'],'STOP_AND_REVIEW')
        folder=Path(result['preparedDir'])
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode),0o700)
        self.assertEqual(stat.S_IMODE((folder/'candidate.eif').stat().st_mode),0o400)
        self.assertEqual(plan.digest(folder/'plan.json'),result['planSha256'])
        self.assertNotIn('sensitive_dummy',json.dumps(result))
        plan.UPLOAD.write_bytes(b'modified')
        self.assertEqual((folder/'candidate.eif').read_bytes(),b'new')
        for path,metadata in old_files.items():
            self.assertEqual(plan.digest(Path(path)),metadata['sha256'])
            self.assertEqual(plan.digest(self.directory/'files'/Path(path).relative_to('/')),metadata['sha256'])
        self.assertEqual(set(self.commands),{('systemctl','show'),('nitro-cli','describe-enclaves'),
                                              ('nitro-cli','describe-eif')})

    def test_modified_manifest_copy_or_source_blocks_staging(self):
        with self.assertRaisesRegex(plan.Halt,'wrong_backup_manifest'):
            plan.prepare(dict(self.receipt,manifestSha256='f'*64),self.pins)
        self.extra.write_text('altered')
        with self.assertRaisesRegex(plan.Halt,'live_file_changed'):
            plan.prepare(self.receipt,self.pins)
        saved=self.directory/'files'/self.extra.relative_to('/')
        saved.write_text('wrong')
        with self.assertRaisesRegex(plan.Halt,'bad_backup_copy'):
            plan.prepare(self.receipt,self.pins)
        self.assertFalse(list(self.root.glob('noir-prepared-*')))

    def test_upload_swapped_or_symlinked(self):
        plan.UPLOAD.write_bytes(b'bad')
        with self.assertRaisesRegex(plan.Halt,'wrong_upload_digest'):
            plan.prepare(self.receipt,self.pins)
        plan.UPLOAD.unlink()
        plan.UPLOAD.symlink_to(plan.LIVE)
        with self.assertRaises(OSError):
            plan.prepare(self.receipt,self.pins)
        self.assertFalse(list(self.root.glob('noir-prepared-*')))

    def test_crc_or_identity_changes_never_publish_plan(self):
        self.bad_crc=True
        with self.assertRaisesRegex(plan.Halt,'unexpected_eif'):
            plan.prepare(self.receipt,self.pins)
        self.bad_crc=False
        self.runtime_checks=1
        self.replace=True
        with self.assertRaisesRegex(plan.Halt,'runtime_changed'):
            plan.prepare(self.receipt,self.pins)
        self.assertFalse(list(self.root.glob('noir-prepared-*/plan.json')))

    @patch('subprocess.check_output')
    def test_no_real_switch_commands_in_step4(self, spawn):
        with self.assertRaisesRegex(plan.Halt,'unexpected_operation'):
            self.real_query('systemctl','stop',plan.SHIM)
        with self.assertRaisesRegex(plan.Halt,'unexpected_operation'):
            self.real_query('nitro-cli','run-enclave')
        spawn.assert_not_called()
