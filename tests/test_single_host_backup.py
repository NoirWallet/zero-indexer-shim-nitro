"""Offline backup drill. No production paths, systemd or Nitro socket."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from scripts import single_host_backup as backup


class SingleHostBackup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live = self.root/'production.eif'
        self.live.write_bytes(b'original')
        pin = backup.sha(self.live)
        pcrs = {f'PCR{i}':str(i+1)*96 for i in range(3)}
        self.expected = dict(enclave=dict(EnclaveName='shim-production',EnclaveCID=16,
            NumberOfCPUs=1,MemoryMiB=2048,State='RUNNING',Flags='NONE'),
            startupExpectedSha256=pin,runtimeAndFileMeasurements=pcrs)
        self.start = self.root/'launcher.sh'
        self.start.write_text('EXPECTED='+pin+'\n# '+pcrs['PCR0']+'\n')
        self.start.chmod(0o750)
        self.dropin = self.root/'local.conf'
        self.dropin.write_text('Environment=REDACTED_EXAMPLE\n')
        for unit in backup.UNITS:
            (self.root/unit).write_text('[Unit]\nDescription=fixture\n')
        self.desc = dict(Measurements=pcrs,CheckCRC=True,EifVersion=4)
        self.identities = iter(['first', 'first'])
        self.row = dict(self.expected['enclave'],Measurements=pcrs)
        self.calls = []
        self.addCleanup(os.umask,os.umask(0o077))
        for k, v in dict(LIVE=self.live,START=self.start,BASE=self.root,read=self.query).items():
            mock = patch.object(backup,k,v)
            mock.start()
            self.addCleanup(mock.stop)

    def query(self,*args):
        self.calls.append(args)
        if args[:2] == ('systemctl','show'):
            unit = args[2]
            self.assertIn(unit,backup.UNITS)
            fields = dict(LoadState='loaded',ActiveState='active',FragmentPath=str(self.root/unit),
                          DropInPaths=str(self.dropin) if unit==backup.UNITS[0] else '',
                          UnitFileState='enabled',NeedDaemonReload='no',Triggers=backup.UNITS[3])
            return '\n'.join(f'{k}={v}' for k,v in fields.items())
        if args == ('nitro-cli','describe-enclaves'):
            return json.dumps([dict(self.row,EnclaveID=next(self.identities))])
        self.assertEqual(args[:3],('nitro-cli','describe-eif','--eif-path'))
        self.assertNotEqual(Path(args[3]),self.live)
        self.assertEqual(Path(args[3]).read_bytes(),b'original')
        return json.dumps(self.desc)

    def test_backup_permissions_copy_identity_and_restore_to_scratch(self):
        result = backup.backup(self.expected)
        out = Path(result['backupDir'])
        self.assertEqual(stat.S_IMODE(out.stat().st_mode),0o700)
        self.assertEqual(result['filesVerified'],7)
        self.assertEqual(result['action'],'STOP_AND_REVIEW')
        self.assertNotIn('REDACTED_EXAMPLE',json.dumps(result))
        self.assertNotIn('first',json.dumps(result))
        self.assertEqual(backup.sha(out/'manifest.json'),result['manifestSha256'])
        self.assertEqual((out/'VERIFIED').read_text(),result['manifestSha256']+'  manifest.json\n')
        manifest = json.loads((out/'manifest.json').read_text())
        # Restore the bytes and file modes only into another temporary directory.
        restored = self.root/'restore'
        restored.mkdir()
        for name, record in manifest['files'].items():
            source = out/'files'/Path(name).relative_to('/')
            self.assertFalse(source.samefile(name))
            self.assertEqual(stat.S_IMODE(source.stat().st_mode),0o600)
            dest = restored/Path(name).name
            dest.write_bytes(source.read_bytes())
            dest.chmod(record['mode'])
            self.assertEqual(backup.sha(dest),record['sha256'])
            self.assertEqual(dest.read_bytes(),Path(name).read_bytes())
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode),stat.S_IMODE(Path(name).stat().st_mode))
        self.identities = iter(['first','first'])
        self.assertNotEqual(backup.backup(self.expected)['backupDir'],str(out))

    def test_changed_eif_or_wrong_runtime_blocks_backup(self):
        self.live.write_bytes(b'changed')
        with self.assertRaisesRegex(backup.Stop,'old_eif_hash_mismatch'):
            backup.backup(self.expected)
        self.row['Flags']='DEBUG_MODE'
        with self.assertRaisesRegex(backup.Stop,'enclave_changed'):
            backup.backup(self.expected)
        self.assertEqual(list(self.root.glob('noir-rollback-*')),[])

    def test_incomplete_backup_never_gets_marker(self):
        self.desc['CheckCRC']=False
        with self.assertRaisesRegex(backup.Stop,'old_copy_crc_failed'):
            backup.backup(self.expected)
        self.desc['CheckCRC']=True
        self.identities=iter(['first','second'])
        with self.assertRaisesRegex(backup.Stop,'enclave_replaced'):
            backup.backup(self.expected)
        self.assertEqual(list(self.root.glob('noir-rollback-*/VERIFIED')),[])

    def test_reject_symlinked_source(self):
        link=self.root/'untrusted'
        link.symlink_to(self.live)
        with patch.object(backup,'LIVE',link), self.assertRaises(backup.Stop):
            backup.backup(self.expected)

    def test_local_command_contains_only_snapshot_pins(self):
        import subprocess,sys
        script=Path(__file__).resolve().parents[1]/'scripts/single_host_backup.py'
        if not (script.parents[1]/'out/production-observation.json').exists():
            self.skipTest('local operator observation unavailable')
        command=subprocess.check_output([sys.executable,'-B',str(script)],text=True)
        self.assertIn('sudo python3 -I -B -',command)
        self.assertNotIn('terminate-enclave --',command)
        self.assertNotIn('systemctl stop',command)
        compile(command.split('\n',1)[1].rsplit('NOIR_BACKUP',1)[0],'<step3>','exec')
