"""Single-slot handoff with the real guard and a mocked host command boundary."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import test_single_host_guard as fixture
from scripts import single_host_guard as g
from scripts import single_host_trial as trial


class TrialTests(unittest.TestCase):
    def setUp(self):
        fx=fixture.GuardTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.fx=fx
        fx.plan['mode']='offline_rehearsal'
        path=fx.prepared/'plan.json'
        path.write_text(json.dumps(fx.plan))
        g.PINS['planSha256']=g.sha(path)
        self.d=Path(g.install(b'guard helper')['guardDir'])
        (self.d/'controller.py').write_text('controller')
        self.binding=dict(guardDir=str(self.d),guardSha256=g.sha(self.d/'guard.py'),
                          planSha256=g.PINS['planSha256'])
        fx.replace(trial,'BINDING',self.binding)
        self.calls=[]
        self.timer=False
        self.clock=0
        self.start_ok=True
        self.doc_ok=True
        self.force_busy=False
        self.cli_id='new-id'
        self.name=trial.name(self.d)
        orig_read=Path.read_text
        def read(path,*args,**kwargs):
            if str(path)=='/proc/sys/kernel/random/boot_id':
                return 'test-boot'
            return orig_read(path,*args,**kwargs)
        fx.replace(Path,'read_text',read)
        fx.replace(g.subprocess,'check_output',self.query)
        fx.replace(g.subprocess,'run',self.execute)
        fx.replace(trial.time,'monotonic',lambda:self.clock)
        fx.replace(trial.time,'sleep',self.sleep)

    def sleep(self,seconds):
        self.clock+=seconds
        if self.clock>1600:
            raise AssertionError('test loop stalled')

    def query(self,args,**kwargs):
        args=tuple(args)
        if args[:2]==('systemctl','show'):
            if args[2]==self.name+'.timer':
                return 'LoadState=loaded\nActiveState=active\nTriggers='+self.name+'.service\n' if self.timer else ''
            if args[2]==self.name+'.service':
                return 'ExecStart={ argv[]=/usr/bin/python3 -I -B '+str(self.d/'controller.py')+' recover ; }'
            if args[2]==g.JOB and self.force_busy:
                return self.fx.query(args,**kwargs).replace('ActiveState=inactive','ActiveState=activating')
        if args[0]=='curl' and args[-1].endswith('/attestation'):
            self.assertIn('tee.zknoir.com:443:127.0.0.1',args)
            self.assertTrue(json.loads(kwargs['input'])['nonce'])
            return b'{"document":"YWJj"}\n200' if self.doc_ok else b'{}'
        return self.fx.query(args,**kwargs)

    def execute(self,args,**kwargs):
        self.calls.append(args)
        if args[0]=='systemd-run':
            self.assertIn('--on-active=600s',args)
            self.assertEqual(args[-1],'recover')
            self.timer=True
        elif args[:2]==['systemctl','stop']:
            self.assertTrue(self.timer and (self.d/'armed.json').is_file())
            self.assertIn(args[2],[g.SHIM,g.TIMER])
            if args[2]==g.SHIM:
                self.assertNotIn(g.TIMER,self.fx.active)
                self.fx.rows=[]
            self.fx.active.remove(args[2])
        elif args[:2]==['nitro-cli','run-enclave']:
            self.assertFalse(self.fx.rows)
            self.assertIn(g.PROXY,self.fx.active)
            self.assertNotIn('--debug-mode',args)
            self.assertEqual(args[-1],str(self.fx.image))
            if self.start_ok:
                self.fx.rows=[self.fx.trial]
                record=dict(self.fx.resources,EnclaveID=self.cli_id)
                kwargs['stdout'].write(json.dumps(record).encode())
            return subprocess.CompletedProcess(args,0 if self.start_ok else 1)
        elif args[:3]==['systemctl','start','--no-block']:
            self.assertEqual(args[3],self.name+'.service')
            trial.recover_worker(g,self.d)
        else:
            self.fx.execute(args,**kwargs)

    def assert_original(self):
        self.assertEqual(self.fx.rows,[self.fx.old])
        self.assertTrue({g.PROXY,g.TIMER,g.SHIM}.issubset(self.fx.active))
        self.assertTrue((self.d/'recovered.json').exists())

    def test_trial_then_expiry_restores_original(self):
        reports=[]
        def advance(seconds):
            if self.clock == 0:
                reports.append(trial.report(g,self.d))
            self.sleep(seconds)
        with patch.object(trial.time,'sleep',advance):
            trial.trial_worker(g,self.d)
        self.assertEqual(reports[0]['phase'],'trial_ready')
        self.assertTrue(reports[0]['timerVerified'])
        self.assertEqual(trial.report(g,self.d)['phase'],'check_recovery')
        self.assertFalse((self.d/'failed.json').exists())
        self.assertEqual(trial.load(self.d/'trial.json')['EnclaveID'],'new-id')
        trial.recover_worker(g,self.d)
        self.assert_original()
        self.assertEqual(trial.report(g,self.d)['phase'],'original_restored')
        n=len(self.calls)
        trial.recover_worker(g,self.d)
        self.assertEqual(n,len(self.calls))

    def test_preflight_refuses_to_stop_without_timer(self):
        with patch.object(trial,'timer_ok',return_value=False):
            trial.trial_worker(g,self.d)
        self.assertEqual(self.fx.rows,[self.fx.old])
        self.assertEqual(len(self.calls),1)
        self.assertFalse((self.d/'armed.json').exists())

    def test_stuck_health_task_aborts_before_shutdown(self):
        self.force_busy=True
        trial.trial_worker(g,self.d)
        self.assert_original()
        self.assertNotIn(['systemctl','stop',g.SHIM],self.calls)

    def test_empty_slot_launch_error_restores_service(self):
        self.start_ok=False
        trial.trial_worker(g,self.d)
        self.assert_original()
        self.assertFalse(any(c[0]=='nitro-cli' and 'terminate-enclave' in c for c in self.calls))

    def test_missing_attestation_reverts(self):
        self.doc_ok=False
        trial.trial_worker(g,self.d)
        self.assert_original()
        self.assertTrue((self.d/'failed.json').exists())

    def test_recover_id_after_worker_exit_before_receipt(self):
        trial.switch(g,self.d)
        (self.d/'trial.json').unlink()
        trial.recover_worker(g,self.d)
        self.assert_original()

    def test_different_id_requires_manual_review(self):
        self.cli_id='unrelated'
        with self.assertRaises(g.GuardError):
            trial.trial_worker(g,self.d)
        self.assertEqual(trial.report(g,self.d)['phase'],'manual_review')
        self.assertEqual(self.fx.rows,[self.fx.trial])
        self.assertFalse(any('terminate-enclave' in c for c in self.calls))

    def test_manual_return(self):
        trial.switch(g,self.d)
        trial.request_return(g,self.d)
        self.assert_original()
        self.assertTrue((self.d/'cancel').exists())

    def test_replay_rejected(self):
        trial.switch(g,self.d)
        with self.assertRaisesRegex(RuntimeError,'session_already_used'):
            trial.switch(g,self.d)
        self.assertEqual(sum('run-enclave' in c for c in self.calls),1)

    def test_generated_trial_controller_and_recovery_digest(self):
        import ast
        import hashlib
        folder=Path(__file__).resolve().parents[1]/'out'
        if not (folder/'single-host-step5b.txt').is_file():
            self.skipTest('operator session artifact unavailable')
        receipt=json.loads((folder/'production-guard-receipt.json').read_text())
        cmd=(folder/'single-host-step5b.txt').read_text().split('\n',1)[1].rsplit('NOIR_TRIAL',1)[0]
        compile(cmd,'<server-command>','exec')
        program=ast.literal_eval(ast.parse(cmd).body[0].value)
        compile(program,'<systemd-worker>','exec')
        for op in ('status','return'):
            command=(folder/('single-host-'+op+'.txt')).read_text()
            self.assertIn(hashlib.sha256(program.encode()).hexdigest(),command)
            self.assertIn(receipt['guardDir']+'/controller.py '+op,command)
        namespace={'__name__':'fixture'}
        exec(cmd.split('os.umask(0o077)\ntry:')[0],namespace)
        self.assertEqual(namespace['BINDING']['guardSha256'],receipt['guardSha256'])
        namespace['session']=lambda:(g,self.d)
        self.d.joinpath('controller.py').unlink()
        def start_worker(*args,**kw):
            self.assertIn('--property=RemainAfterExit=yes',args)
            self.assertIn('--no-block',args)
            self.assertEqual(args[-1],'trial')
            self.assertTrue((self.d/'controller.py').is_file())
        namespace['command']=start_worker
        def simulate_ssh_disconnect(seconds):
            raise InterruptedError()
        with patch.object(trial.time,'sleep',simulate_ssh_disconnect):
            with self.assertRaises(InterruptedError):
                namespace['install'](program.encode())
        self.assertEqual((self.d/'controller.py').read_text(),program)
        with self.assertRaisesRegex(RuntimeError,'already_submitted'):
            namespace['install'](program.encode())

    def test_timer_loss_during_startup(self):
        trial.switch(g,self.d)
        self.timer=False
        with self.assertRaisesRegex(RuntimeError,'insufficient_timer_protection'):
            trial.wait_for_trial(g,self.d,self.fx.plan,'new-id')
        trial.recover_worker(g,self.d)
        self.assert_original()
