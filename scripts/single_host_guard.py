"""Step 5a. The local generator emits an installer that can only schedule a probe."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

SHIM = 'noir-shim.service'
PROXY = 'noir-gvproxy.service'
TIMER = 'noir-shim-health.timer'
JOB = 'noir-shim-health.service'
LIVE = '/opt/zero-indexer/shim-production.eif'
START = '/usr/local/sbin/noir-enclave-start.sh'
PCRS = ('PCR0','PCR1','PCR2')
HEALTH_GET = ('curl','-q','--noproxy','*','--http2','--tlsv1.3','--resolve',
              'tee.zknoir.com:443:127.0.0.1','--silent','--max-time','6',
              '--output','/dev/null','--write-out','%{http_version} %{response_code}',
              'https://tee.zknoir.com/healthz')
# Filled in by the local generator. Neither the server nor the upload selects pins.
PINS = None


class GuardError(Exception):
    pass


def check(ok, label):
    if not ok:
        raise GuardError(label)


def sha(path):
    check(stat.S_ISREG(path.lstat().st_mode), 'not_regular_file')
    h = hashlib.sha256()
    with path.open('rb') as f:
        for part in iter(lambda: f.read(1048576), b''):
            h.update(part)
    return h.hexdigest()


def private(path):
    s = path.lstat()
    check(stat.S_ISDIR(s.st_mode) and s.st_uid == os.geteuid() and not s.st_mode & 0o077,
          'unsafe_directory')


def save(path, obj):
    # Publish completed records atomically. Do not replace an earlier receipt.
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False) as f:
        data = json.dumps(obj, sort_keys=True).encode()
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.link(f.name, str(path))
    os.unlink(f.name)


def read_only(*args):
    check(args[:2] in (('nitro-cli','describe-enclaves'),('systemctl','show')) or args == HEALTH_GET,
          'unknown_read_command')
    return subprocess.check_output(args, timeout=14, stderr=subprocess.DEVNULL, universal_newlines=True)


def local_health():
    try:
        return read_only(*HEALTH_GET).strip() in ('2 200','2.0 200')
    except (OSError, subprocess.SubprocessError):
        return False


def unit(name):
    text = read_only('systemctl','show',name,'--no-pager',
                     '--property=ActiveState,LoadState,NeedDaemonReload,MainPID,Triggers,FragmentPath,DropInPaths')
    return dict(line.split('=',1) for line in text.splitlines() if '=' in line)


def verify_files(prepared, include_candidate):
    private(prepared)
    check(prepared == Path(PINS['preparedDir']), 'prepared_directory_changed')
    check(sha(prepared/'plan.json') == PINS['planSha256'], 'wrong_plan')
    plan = json.loads((prepared/'plan.json').read_text())
    receipt = plan['receipt']
    backup = Path(receipt['backupDir'])
    private(backup)
    check(receipt['manifestSha256'] == PINS['manifestSha256'] == sha(backup/'manifest.json'),
          'wrong_backup_manifest')
    manifest = json.loads((backup/'manifest.json').read_text())
    check(manifest['enclave'] == plan['resources'] and not plan['review']
          and plan['oldMeasurements'] == manifest['measurements']
          and manifest['files'][LIVE]['sha256'] == receipt['oldEifSha256']
          and START in manifest['files'], 'wrong_rollback_inputs')
    for name, rec in manifest['files'].items():
        path = Path(name)
        s = path.lstat()
        check(sha(path) == rec['sha256'] and stat.S_IMODE(s.st_mode) == rec['mode']
              and s.st_uid == rec['uid'] and s.st_gid == rec['gid'], 'old_installation_changed')
        if include_candidate:
            check(sha(backup/'files'/path.relative_to('/')) == rec['sha256'], 'bad_backup_copy')
    if include_candidate:
        check(sha(prepared/'candidate.eif') == PINS['candidateSha256'] == plan['candidate']['sha256'],
              'wrong_candidate')
    for name, rec in manifest['units'].items():
        u = unit(name)
        check(u.get('LoadState') == 'loaded' and u.get('NeedDaemonReload') == 'no'
              and [u.get('FragmentPath')] + u.get('DropInPaths','').split() == rec['files'],
              'unit_definition_changed')
        if name == PROXY:
            check(u.get('ActiveState') == 'active', 'proxy_down')
            if include_candidate:
                check(u.get('MainPID') == rec['pid'], 'proxy_replaced')
        if name == TIMER:
            check(JOB in u.get('Triggers','').split(), 'health_timer_changed')
        if include_candidate and name in (TIMER, SHIM):
            check(u.get('ActiveState') == 'active','old_service_or_timer_inactive')
    return plan


def slot(plan, trial_id=None):
    rows = json.loads(read_only('nitro-cli','describe-enclaves'))
    check(isinstance(rows,list) and len(rows) <= 1, 'unexpected_enclave_count')
    if not rows:
        return 'empty', None
    row = rows[0]
    eid = row.get('EnclaveID')
    check(eid and all(row.get(k) == v for k,v in plan['resources'].items()), 'unexpected_instance')
    p = row.get('Measurements',{})
    if all(p.get(k) == plan['oldMeasurements'][k] for k in PCRS):
        return 'old', eid
    check(trial_id and eid == trial_id and all(p.get(k) == plan['candidate']['pcrs'][k] for k in PCRS),
          'unidentified_instance')
    return 'trial', eid


def probe(folder):
    # The probe never enters the recovery path. It can only publish its own result.
    check(os.environ.get('INVOCATION_ID') and os.getppid() == 1,'not_system_manager')
    plan = verify_files(folder.parent, True)
    before = slot(plan)
    check(before[0] == 'old', 'old_instance_missing')
    check(local_health(), 'loopback_tls_h2_health_failed')
    check(slot(plan) == before, 'instance_changed_during_probe')
    return dict(callback='ok',oldInstanceUnchanged=True,oldHealth='HTTP/2 200',
                originalVerified=True,candidateVerified=True,backupVerified=True)


def wait_for(predicate, seconds, failure):
    end = time.monotonic()+seconds
    while True:
        if predicate():
            return
        check(time.monotonic() < end, failure)
        time.sleep(2)


def restore(plan, trial_id):
    # This is reached only by a separately armed, session-bound recovery service.
    kind, eid = slot(plan, trial_id)
    if kind == 'trial':
        check(unit(SHIM).get('ActiveState') == 'inactive', 'unexpected_shim_service')
        check(slot(plan,trial_id) == (kind,eid), 'instance_changed')
        subprocess.run(['nitro-cli','terminate-enclave','--enclave-id',eid],
                       check=True,timeout=70,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        wait_for(lambda: slot(plan,trial_id)[0] == 'empty', 40, 'slot_not_released')
        kind = 'empty'
    if kind == 'empty':
        check(unit(SHIM).get('ActiveState') in ('inactive','failed'), 'unexpected_service_state')
        check(slot(plan)[0]=='empty','slot_busy')
        subprocess.run(['systemctl','start',SHIM], check=True,timeout=135)
    # The CLI computes PCRs asynchronously. Never treat missing PCRs as success.
    def old_measured():
        try:
            return slot(plan)[0]=='old'
        except GuardError:
            return False
    wait_for(old_measured, 45, 'old_instance_missing')
    check(unit(SHIM).get('ActiveState') == 'active', 'old_service_inactive')
    wait_for(local_health, 210, 'old_tls_health_failed')
    check(slot(plan)[0]=='old','old_pcr_mismatch')
    if unit(TIMER).get('ActiveState') != 'active':
        subprocess.run(['systemctl','start',TIMER], check=True,timeout=30)
    check(unit(TIMER).get('ActiveState')=='active','timer_not_restored')
    return dict(callback='original_healthy',oldPcrsMatch=True,oldHealth='HTTP/2 200',timerActive=True)


def recover(folder):
    # A later switch controller must create a new, boot-specific lease before downtime.
    # No lease exists after installing the guard or probing the timer.
    arm = folder/'armed.json'
    check(arm.is_file() and not arm.is_symlink() and (folder/'probe.json').is_file(), 'not_armed')
    lease = json.loads(arm.read_text())
    check(lease['planSha256']==PINS['planSha256'] and lease['guardSha256']==sha(folder/'guard.py')
          and lease['bootId']==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
          and lease['session']==folder.name and not (folder/'recovered.json').exists(),
          'wrong_or_completed_session')
    plan = verify_files(folder.parent, False)
    record = folder/'trial.json'
    eid = json.loads(record.read_text())['EnclaveID'] if record.exists() else None
    return restore(plan,eid)


def callback(folder, mode):
    private(folder)
    check(mode in ('probe','recover'),'unknown_mode')
    target = folder/('probe.json' if mode=='probe' else 'recovered.json')
    with (folder/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            status = probe(folder) if mode == 'probe' else recover(folder)
        except Exception as exc:
            reason = str(exc) if isinstance(exc,GuardError) else type(exc).__name__
            save(folder/(mode+'-error.json'),dict(callback='failed',reason=reason))
            return 1
        save(target,status)
        return 0


def install(program):
    prepared = Path(PINS['preparedDir'])
    plan = verify_files(prepared, True)
    old = slot(plan)
    check(old[0]=='old','not_original')
    folder = Path(tempfile.mkdtemp(prefix='guard-',dir=str(prepared)))
    script = folder/'guard.py'
    with script.open('xb') as f:
        f.write(program)
        f.flush()
        os.fsync(f.fileno())
    script.chmod(0o400)
    code_hash = sha(script)
    check(code_hash==hashlib.sha256(program).hexdigest(),'guard_write_failed')
    name = 'noir-check-'+folder.name
    subprocess.run(['systemd-run','--quiet','--unit='+name,'--on-active=5s',
                    '--timer-property=AccuracySec=1s','--property=Type=oneshot',
                    '--property=TimeoutStartSec=120s',sys.executable,'-I','-B',str(script),'probe'],
                   check=True,timeout=20,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    done = folder/'probe.json'
    failure = folder/'probe-error.json'
    wait_for(lambda: done.exists() or failure.exists(), 105, 'probe_timeout')
    if failure.exists():
        raise GuardError(json.loads(failure.read_text())['reason'])
    result = json.loads(done.read_text())
    check(result['callback']=='ok' and sha(script)==code_hash and slot(plan)==old,
          'probe_result_or_original_changed')
    check(all(unit(n).get('ActiveState')=='active' for n in (SHIM,PROXY,TIMER)), 'service_state_changed')
    return dict(phase='guard_probe',action='STOP_AND_REVIEW',guardDir=str(folder),
                guardSha256=code_hash,timerProbePassed=True,rollbackArmed=False,
                trialStarted=False,review=[],**result)


if __name__ == '__main__':
    # Build the pasteable script locally. The only scheduled action here is "probe".
    root = Path(__file__).resolve().parents[1]/'out'
    report = json.loads((root/'production-preparation-receipt.json').read_text())
    backup = json.loads((root/'production-backup-receipt.json').read_text())
    check(report['offlinePcrChecks'] and report['sameEnclaveRunning'] and not report['review']
          and report['candidateSha256']==sha(root/'production-candidate/a/candidate.eif'),
          'wrong_step4_receipt')
    pins = {k:report[k] for k in ('preparedDir','planSha256','candidateSha256')}
    pins['manifestSha256'] = backup['manifestSha256']
    src = Path(__file__).read_text().split("if __name__ == '__main__':")[0]
    src = src.replace('PINS = None','PINS = '+repr(pins))
    program = src.split('def install(program):')[0] + """
if __name__ == '__main__':
    os.umask(0o077)
    check(os.geteuid()==0 and len(sys.argv)==2, 'invalid_invocation')
    sys.exit(callback(Path(__file__).resolve().parent,sys.argv[1]))
"""
    print("sudo python3 -I -B - <<'NOIR_TIMER_PROBE'")
    print("program = r'''"+program+"'''")
    print("exec(compile(program.split(\"if __name__ == '__main__':\")[0],'<guard>','exec'))")
    print(src[src.index('def install(program):'):])
    print("""os.umask(0o077)
try:
    check(os.geteuid()==0, 'root_required')
    print(json.dumps(install(program.encode()),indent=2))
except Exception as err:
    reason = str(err) if isinstance(err,GuardError) else type(err).__name__
    print(json.dumps(dict(phase='guard_probe_failed',action='STOP_AND_REVIEW',reason=reason)))
    sys.exit(1)
NOIR_TIMER_PROBE""")
