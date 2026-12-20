"""Guard lifecycle in a private fixture. No EC2, systemd or network access."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import single_host_guard as g


class GuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        self.root = Path(temp.name)
        self.old_pcr = {k: str(i+1)*96 for i,k in enumerate(g.PCRS)}
        self.new_pcr = {k: str(i+4)*96 for i,k in enumerate(g.PCRS)}
        self.resources = dict(EnclaveCID=16, NumberOfCPUs=1, MemoryMiB=2048, Flags='NONE',
                              EnclaveName='shim-production', State='RUNNING')
        self.old = dict(self.resources,EnclaveID='old-id',Measurements=self.old_pcr)
        self.trial = dict(self.resources,EnclaveID='new-id',Measurements=self.new_pcr)
        self.rows=[self.old]
        backup=self.root/'backup'
        backup.mkdir()
        files={}
        for key in ['LIVE','START']:
            path=self.root/key
            path.write_text(key)
            dest=backup/'files'/path.relative_to('/')
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_text(key)
            files[str(path)]=dict(uid=os.geteuid(),gid=os.getegid(),mode=0o600,sha256=g.sha(path))
            self.replace(g,key,str(path))
        self.prepared=self.root/'prepared'
        self.prepared.mkdir()
        self.image=self.prepared/'candidate.eif'
        self.image.write_bytes(b'new')
        units={k:{'files':['/etc/'+k], 'pid':'123','enabled':'enabled'}
               for k in (g.SHIM,g.PROXY,g.TIMER,g.JOB)}
        g.save(backup/'manifest.json',dict(files=files,enclave=self.resources,
                                         measurements=self.old_pcr,units=units))
        receipt=dict(backupDir=str(backup),manifestSha256=g.sha(backup/'manifest.json'),
                     oldEifSha256=files[g.LIVE]['sha256'])
        self.plan=dict(receipt=receipt,review=[],resources=self.resources,
                       oldMeasurements=self.old_pcr,candidate=dict(sha256=g.sha(self.image),pcrs=self.new_pcr))
        g.save(self.prepared/'plan.json',self.plan)
        pins=dict(preparedDir=str(self.prepared),planSha256=g.sha(self.prepared/'plan.json'),
                  manifestSha256=receipt['manifestSha256'],candidateSha256=g.sha(self.image))
        self.replace(g,'PINS',pins)
        self.active={g.SHIM,g.PROXY,g.TIMER}
        self.calls=[]
        self.http='2 200'
        self.replace(g.subprocess,'check_output',self.query)
        self.replace(g.subprocess,'run',self.execute)
        self.replace(g.os,'getppid',lambda:1)
        env=patch.dict(os.environ,{'INVOCATION_ID':'timer-probe'})
        env.start()
        self.addCleanup(env.stop)

    def replace(self,obj,key,value):
        mock=patch.object(obj,key,value)
        mock.start()
        self.addCleanup(mock.stop)

    def query(self,args,**kwargs):
        if args[:2]==('systemctl','show'):
            k=args[2]
            state='active' if k in self.active else 'inactive'
            return ('LoadState=loaded\nActiveState='+state+'\nNeedDaemonReload=no\nMainPID=123\n'
                    'FragmentPath=/etc/'+k+'\nTriggers='+g.JOB+'\n')
        if args==('nitro-cli','describe-enclaves'):
            return json.dumps(self.rows)
        self.assertEqual(args,g.HEALTH_GET)
        return self.http

    def execute(self,args,**kwargs):
        self.calls.append(args)
        if args[0]=='systemd-run':
            self.assertEqual(args[-1],'probe')
            self.assertIn('--on-active=5s',args)
            g.callback(Path(args[-2]).parent,'probe')
        elif args==['nitro-cli','terminate-enclave','--enclave-id','new-id']:
            self.rows=[]
        elif args==['systemctl','start',g.SHIM]:
            self.assertFalse(self.rows)
            self.rows=[self.old]
            self.active.add(g.SHIM)
        elif args==['systemctl','start',g.TIMER]:
            self.assertEqual(self.rows,[self.old])
            self.active.add(g.TIMER)
        else:
            self.fail(str(args))

    def test_timer_probe_no_service_control(self):
        report=g.install(b'test helper')
        self.assertFalse(report['trialStarted'])
        self.assertFalse(report['rollbackArmed'])
        self.assertTrue(report['timerProbePassed'])
        self.assertEqual(len(self.calls),1)
        folder=Path(report['guardDir'])
        self.assertFalse((folder/'armed.json').exists())
        self.assertEqual(g.callback(folder,'recover'),1)
        self.assertEqual(len(self.calls),1)

    def test_wrong_http_version_or_tls_failure_blocks(self):
        for self.http in ['1.1 200','2 503','']:
            with self.assertRaisesRegex(g.GuardError,'loopback_tls_h2_health_failed'):
                g.install(b'test helper')
        self.assertTrue(all(c[0]=='systemd-run' for c in self.calls))

    def test_plan_and_candidate_drift(self):
        self.image.write_text('corrupted')
        with self.assertRaisesRegex(g.GuardError,'wrong_candidate'):
            g.install(b'test helper')
        (self.prepared/'plan.json').write_text('{}')
        with self.assertRaisesRegex(g.GuardError,'wrong_plan'):
            g.install(b'test helper')
        self.assertEqual(self.calls,[])

    def test_unknown_enclave_never_terminated(self):
        for rows in ([self.old,self.trial],[dict(self.trial,Flags='DEBUG_MODE')],
                     [dict(self.trial,Measurements={})],[dict(self.trial,EnclaveID='other')]):
            self.rows=rows
            with self.assertRaises(g.GuardError):
                g.restore(self.plan,'new-id')
        self.assertFalse(self.calls)

    def test_pinned_enclave_recovery_and_timer_order(self):
        self.rows=[self.trial]
        self.active={g.PROXY}
        result=g.restore(self.plan,'new-id')
        self.assertTrue(result['timerActive'])
        self.assertEqual(self.calls,[['nitro-cli','terminate-enclave','--enclave-id','new-id'],
                                     ['systemctl','start',g.SHIM],['systemctl','start',g.TIMER]])
        g.restore(self.plan,'new-id')
        self.assertEqual(len(self.calls),3)

    def test_empty_slot_recovers_without_terminating(self):
        self.rows=[]
        self.active={g.PROXY}
        g.restore(self.plan,None)
        self.assertEqual(self.calls,[['systemctl','start',g.SHIM],['systemctl','start',g.TIMER]])

    def test_armed_recovery_requires_matching_boot_session_and_real_trial_id(self):
        report=g.install(b'guard helper')
        folder=Path(report['guardDir'])
        lease=dict(planSha256=g.PINS['planSha256'],guardSha256=report['guardSha256'],
                   bootId='old-boot',session=folder.name)
        g.save(folder/'armed.json',lease)
        self.rows=[self.trial]
        self.active={g.PROXY}
        old_read=Path.read_text
        def read(path,*args,**kwargs):
            if str(path)=='/proc/sys/kernel/random/boot_id':
                return 'current-boot\n'
            return old_read(path,*args,**kwargs)
        with patch.object(Path,'read_text',read):
            with self.assertRaisesRegex(g.GuardError,'wrong_or_completed_session'):
                g.recover(folder)
            lease['bootId']='current-boot'
            (folder/'armed.json').write_text(json.dumps(lease))
            with self.assertRaisesRegex(g.GuardError,'unidentified_instance'):
                g.recover(folder)
            self.assertEqual(len(self.calls),1)
            g.save(folder/'trial.json',{'EnclaveID':'new-id'})
            self.assertEqual(g.callback(folder,'recover'),0)
            self.assertEqual(self.rows,[self.old])
            with self.assertRaisesRegex(g.GuardError,'wrong_or_completed_session'):
                g.recover(folder)
            self.assertEqual(len(self.calls),4)
