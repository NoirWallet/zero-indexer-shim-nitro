"""One guarded maintenance trial. Only the generated, session-pinned entry runs on EC2."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types

# Replaced by the local generator using the operator's two receipts.
BINDING = None
WINDOW = 600


def require(ok, code):
    if not ok:
        raise RuntimeError(code)


def session():
    d = Path(BINDING['guardDir'])
    for p in (d.parent, d):
        s = p.lstat()
        require(p.is_dir() and not p.is_symlink() and s.st_uid == os.geteuid()
                and not s.st_mode & 0o077, 'unsafe_session_directory')
    path = d/'guard.py'
    data = path.read_bytes()
    require(not path.is_symlink() and hashlib.sha256(data).hexdigest()==BINDING['guardSha256'],
            'guard_digest_mismatch')
    g = types.ModuleType('pinned_guard')
    exec(compile(data,str(path),'exec'),g.__dict__)
    require(g.PINS['planSha256']==BINDING['planSha256'] and g.PINS['preparedDir']==str(d.parent),
            'wrong_session')
    return g,d


def command(*args,timeout=25):
    subprocess.run(list(args),timeout=timeout,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL,check=True)


def reason(e):
    return str(e) if type(e) is RuntimeError and str(e).isidentifier() else type(e).__name__


def load(path):
    return json.loads(path.read_text())


def name(d):
    return 'noir-return-'+d.name


def healthy_original(g,d):
    require(not any((d/f).exists() for f in ['armed.json','trial.json','launch.json','recover-error.json',
                                             'recovered.json','failed.json','cancel']), 'session_already_used')
    probe=load(d/'probe.json')
    require(probe['callback']=='ok' and probe['oldInstanceUnchanged'] is True
            and probe['oldHealth']=='HTTP/2 200','probe_not_verified')
    plan=g.verify_files(d.parent,True)
    require(plan['mode']=='offline_rehearsal' and plan['resources']==dict(
        EnclaveName='shim-production',EnclaveCID=16,NumberOfCPUs=1,MemoryMiB=2048,
        State='RUNNING',Flags='NONE'), 'resource_mismatch')
    old=g.slot(plan)
    require(old[0]=='old' and g.local_health(), 'old_runtime_or_health_failed')
    return plan,old


def timer_ok(g,d):
    timer=g.unit(name(d)+'.timer')
    if (timer.get('ActiveState')!='active' or timer.get('LoadState')!='loaded'
            or name(d)+'.service' not in timer.get('Triggers','').split()):
        return False
    entry=g.read_only('systemctl','show',name(d)+'.service','--no-pager','--property=ExecStart')
    return str(d/'controller.py')+' recover' in entry


def arm(g,d):
    script=d/'controller.py'
    launched=time.monotonic()
    command('systemd-run','--quiet','--unit='+name(d),'--on-active='+str(WINDOW)+'s',
            '--timer-property=AccuracySec=1s','--property=Type=oneshot',
            '--property=TimeoutStartSec=900s',sys.executable,'-I','-B',str(script),'recover')
    require(timer_ok(g,d),'timer_not_verified')
    g.save(d/'armed.json',dict(planSha256=g.PINS['planSha256'],guardSha256=BINDING['guardSha256'],
           bootId=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),session=d.name,
           controllerSha256=g.sha(script),deadline=launched+WINDOW,window=WINDOW))
    require(timer_ok(g,d),'timer_disappeared')


def safe_to_proceed(g,d):
    require(not (d/'cancel').exists(), 'return_requested')
    require(timer_ok(g,d) and time.monotonic()+120 < load(d/'armed.json')['deadline'],
            'insufficient_timer_protection')


def record_launch(g,d,plan):
    # The CLI's own stdout is durable even if the controller exits after launch.
    if (d/'trial.json').exists():
        return load(d/'trial.json')['EnclaveID']
    raw=d/'launch.json'
    if not raw.is_file() or not raw.stat().st_size:
        return None
    try:
        reply=load(raw)
    except (ValueError,UnicodeError):
        return None
    keys=('EnclaveName','EnclaveCID','NumberOfCPUs','MemoryMiB')
    if not (isinstance(reply,dict) and all(reply.get(k)==plan['resources'][k] for k in keys)
            and isinstance(reply.get('EnclaveID'),str) and reply['EnclaveID']):
        return None
    g.save(d/'trial.json',{'EnclaveID':reply['EnclaveID']})
    return reply['EnclaveID']


def launch(g,d,plan):
    with (d/'launch.json').open('xb') as log:
        proc=subprocess.run(['nitro-cli','run-enclave','--enclave-name','shim-production',
              '--cpu-count','1','--memory','2048','--enclave-cid','16',
              '--eif-path',str(d.parent/'candidate.eif')],timeout=100,stdin=subprocess.DEVNULL,
              stdout=log,stderr=subprocess.DEVNULL)
        log.flush()
        os.fsync(log.fileno())
    eid=record_launch(g,d,plan)
    require(proc.returncode==0 and eid,'candidate_launch_failed')
    return eid


def switch(g,d):
    plan,old=healthy_original(g,d)
    arm(g,d)
    safe_to_proceed(g,d)
    command('systemctl','stop',g.TIMER)
    require(g.unit(g.TIMER).get('ActiveState')=='inactive','health_timer_not_paused')
    g.wait_for(lambda:g.unit(g.JOB).get('ActiveState')=='inactive',25,'health_job_busy')
    require(g.slot(plan)==old and g.unit(g.SHIM).get('ActiveState')=='active','old_instance_changed')
    safe_to_proceed(g,d)
    command('systemctl','stop',g.SHIM,timeout=80)
    require(g.unit(g.SHIM).get('ActiveState')=='inactive','old_service_not_stopped')
    g.wait_for(lambda:g.slot(plan)[0]=='empty',25,'old_slot_not_released')
    safe_to_proceed(g,d)
    require(g.unit(g.PROXY).get('ActiveState')=='active' and g.slot(plan)[0]=='empty','slot_or_proxy_changed')
    eid=launch(g,d,plan)
    return plan,eid


def challenge():
    payload=json.dumps({'nonce':base64.b64encode(os.urandom(32)).decode()}).encode()
    data=subprocess.check_output(['curl','-q','--noproxy','*','--http1.1','--tlsv1.3',
              '--resolve','tee.zknoir.com:443:127.0.0.1','--max-time','10','--silent','--fail',
              '--max-filesize','65536','--write-out','\n%{response_code}','-H','Content-Type: application/json','--data-binary','@-',
              'https://tee.zknoir.com/attestation'],input=payload,timeout=13,stderr=subprocess.DEVNULL)
    body,_,code=data.rpartition(b'\n')
    require(code==b'200' and len(body)<=65536 and base64.b64decode(json.loads(body)['document'],validate=True),
            'document_missing')


def wait_for_trial(g,d,plan,eid):
    def measured():
        try:
            return g.slot(plan,eid)==('trial',eid)
        except g.GuardError:
            return False
    g.wait_for(measured,35,'candidate_pcr_not_ready')
    def ready():
        safe_to_proceed(g,d)
        require(measured(),'trial_disappeared')
        return g.local_health()
    g.wait_for(ready,180,'candidate_tls_timeout')
    challenge()
    require(ready(),'candidate_health_changed')
    g.save(d/'ready.json',dict(runtimePcrsMatch=True,health='HTTP/2 200',
                               documentReceived=True,remoteVerificationRequired=True))


def restore_locked(g,d):
    if (d/'recovered.json').exists():
        return
    require((d/'armed.json').is_file(),'no_recovery_lease')
    require(load(d/'armed.json')['controllerSha256']==g.sha(d/'controller.py'),'controller_changed')
    # A missing receipt never authorizes killing by CID or name. Only recover
    # the ID from this session's own CLI output, then let the guard check PCRs.
    if not (d/'trial.json').exists() and (d/'launch.json').exists():
        plan=g.verify_files(d.parent,False)
        record_launch(g,d,plan)
    result=g.recover(d)
    g.save(d/'recovered.json',result)


def locked(d):
    f=(d/'lock').open('a')
    fcntl.flock(f,fcntl.LOCK_EX)
    return f


def recover_worker(g,d):
    with locked(d):
        if not (d/'armed.json').exists() or (d/'recovered.json').exists():
            return
        try:
            if not (d/'returning.json').exists():
                g.save(d/'returning.json',dict(recovery=True))
            restore_locked(g,d)
        except Exception as e:
            if not (d/'recover-error.json').exists():
                g.save(d/'recover-error.json',dict(reason=reason(e)))
            raise


def trial_worker(g,d):
    # systemd owns this process and the Nitro CLI supervisor. Keep the oneshot
    # active after the worker exits. Do not rely on the SSH process surviving.
    try:
        with locked(d):
            plan,eid=switch(g,d)
        wait_for_trial(g,d,plan,eid)
        failures=0
        while time.monotonic() < load(d/'armed.json')['deadline']-10:
            if (d/'returning.json').exists() or (d/'recovered.json').exists():
                return
            require(not (d/'cancel').exists(),'return_requested')
            require(timer_ok(g,d),'recovery_timer_lost')
            failures=0 if g.local_health() else failures+1
            require(failures<2,'health_lost')
            time.sleep(12)
    except Exception as exc:
        if not (d/'failed.json').exists():
            g.save(d/'failed.json',dict(reason=reason(exc)))
        if (d/'armed.json').exists():
            recover_worker(g,d)


def request_return(g,d):
    if (d/'recovered.json').exists():
        return
    if not (d/'cancel').exists():
        g.save(d/'cancel',dict(request='early_return'))
    if (d/'armed.json').exists():
        command('systemctl','start','--no-block',name(d)+'.service')


def report(g,d):
    state = 'preparing'
    if (d/'armed.json').exists():
        state='starting_trial'
    if (d/'ready.json').exists():
        state='trial_ready'
    if (d/'failed.json').exists() or (d/'cancel').exists():
        state='return_requested'
    if (d/'returning.json').exists():
        state='restoring_original'
    if (d/'recover-error.json').exists():
        state='manual_review'
    if (d/'recovered.json').exists():
        state='original_restored'
    r=dict(phase=state)
    if state=='original_restored':
        r.update(load(d/'recovered.json'))
    elif state=='trial_ready':
        r.update(load(d/'ready.json'))
    if (d/'armed.json').exists() and state!='original_restored':
        r['remainingSeconds']=max(0,int(load(d/'armed.json')['deadline']-time.monotonic()))
        r['timerVerified']=timer_ok(g,d)
        if state=='trial_ready' and (not r['timerVerified'] or not r['remainingSeconds']):
            r['phase']='check_recovery'
    for f in ['failed','recover-error']:
        if (d/(f+'.json')).exists():
            r[f]=load(d/(f+'.json'))['reason']
    return r


def install(program):
    g,d=session()
    check_path=d/'controller.py'
    with locked(d):
        require(not check_path.exists(),'already_submitted_use_status')
        healthy_original(g,d)
        with check_path.open('xb') as f:
            f.write(program)
            f.flush()
            os.fsync(f.fileno())
        check_path.chmod(0o400)
        require(g.sha(check_path)==hashlib.sha256(program).hexdigest(),'controller_copy_failed')
        command('systemd-run','--quiet','--no-block','--unit=noir-trial-'+d.name,
                '--property=Type=oneshot','--property=RemainAfterExit=yes','--property=TimeoutStartSec=1500s',
                sys.executable,'-I','-B',str(check_path),'trial')
    end=time.monotonic()+420
    previous=None
    while True:
        r=report(g,d)
        if r['phase']!=previous:
            print(json.dumps(r),flush=True)
            previous=r['phase']
        if r['phase'] in ('trial_ready','original_restored','manual_review','check_recovery') or (
                r.get('failed') and not (d/'armed.json').exists()) or time.monotonic()>=end:
            return
        time.sleep(2)


if __name__ == '__main__':
    # Generate local, copyable commands only. No SSH, Power or Nitro access.
    root=Path(__file__).resolve().parents[1]/'out'
    probe=json.loads((root/'production-guard-receipt.json').read_text())
    prep=json.loads((root/'production-preparation-receipt.json').read_text())
    source=(root/'single-host-step5a.txt').read_text()
    import ast
    guard=ast.literal_eval(ast.parse(source.split('\n',1)[1].rsplit('NOIR_TIMER_PROBE',1)[0]).body[0].value)
    require(probe['timerProbePassed'] and probe['oldInstanceUnchanged'] and probe['oldHealth']=='HTTP/2 200'
            and not probe['rollbackArmed'] and not probe['trialStarted'] and not probe['review']
            and hashlib.sha256(guard.encode()).hexdigest()==probe['guardSha256']
            and Path(probe['guardDir']).parent==Path(prep['preparedDir']),'receipt_mismatch')
    binding={k:probe[k] for k in ('guardDir','guardSha256')}
    binding['planSha256']=prep['planSha256']
    src=Path(__file__).read_text().split("if __name__ == '__main__':")[0]
    src=src.replace('BINDING = None','BINDING = '+repr(binding))
    worker=src.split('def install(program):')[0]+"""
if __name__ == '__main__':
    os.umask(0o077)
    require(os.geteuid()==0 and len(sys.argv)==2,'invalid_invocation')
    guard,folder=session()
    op=sys.argv[1]
    if op in ('trial','recover'):
        require(os.getppid()==1 and os.environ.get('INVOCATION_ID'),'systemd_required')
        try:
            if op=='trial':
                trial_worker(guard,folder)
            else:
                recover_worker(guard,folder)
        except Exception:
            # Keep the Nitro child cgroup alive if identification needs review.
            sys.exit(0 if op=='trial' else 1)
    elif op in ('status','return'):
        if op=='return':
            request_return(guard,folder)
        print(json.dumps(report(guard,folder),indent=2))
    else:
        sys.exit(1)
"""
    command_text="sudo python3 -I -B - <<'NOIR_TRIAL'\nprogram = r'''"+worker+"'''\n"
    command_text+="exec(compile(program.split(\"if __name__ == '__main__':\")[0],'<controller>','exec'))\n"
    command_text+=src[src.index('def install(program):'):]
    command_text+="""os.umask(0o077)
try:
    require(os.geteuid()==0,'root_required')
    install(program.encode())
except Exception as exc:
    print(json.dumps(dict(phase='check_status_do_not_repeat',reason=reason(exc))))
    sys.exit(1)
NOIR_TRIAL
"""
    (root/'single-host-step5b.txt').write_text(command_text)
    digest=hashlib.sha256(worker.encode()).hexdigest()
    script=Path(probe['guardDir'])/'controller.py'
    for op in ('status','return'):
        (root/('single-host-'+op+'.txt')).write_text(
            "echo '"+digest+"  "+str(script)+"' | sudo sha256sum -c - && sudo python3 -I -B "+str(script)+" "+op+"\n")
