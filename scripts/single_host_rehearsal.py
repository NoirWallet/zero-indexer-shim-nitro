"""Generate step 4 for the operator. The server prepares files only, never switches."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile

BASE = Path('/opt')
LIVE = BASE/'zero-indexer/shim-production.eif'
START = Path('/usr/local/sbin/noir-enclave-start.sh')
UPLOAD = Path('/home/ec2-user/noir-candidate-96abdd1e9d7c.eif')
SHIM, PROXY, TIMER, HEALTH = ('noir-shim.service','noir-gvproxy.service',
                             'noir-shim-health.timer','noir-shim-health.service')


class Halt(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Halt(reason)


def digest(path):
    require(stat.S_ISREG(path.lstat().st_mode), 'not_regular_file')
    h = hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda: f.read(1048576), b''):
            h.update(data)
    return h.hexdigest()


def put(path, data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    path.chmod(0o400)
    require(digest(path) == hashlib.sha256(data).hexdigest(), 'write_check_failed')


def query(*args):
    # No control commands, shell evaluation, or network requests.
    require(args[:2] in [('systemctl','show'),('nitro-cli','describe-enclaves'),
                         ('nitro-cli','describe-eif')], 'unexpected_operation')
    return subprocess.check_output(args, timeout=30, stderr=subprocess.DEVNULL,
                                   universal_newlines=True)


def check_pcr(info, pins):
    require(all(info['Measurements'].get(k) == pins[k] for k in ('PCR0','PCR1','PCR2')),
            'pcr_mismatch')


def describe(path, pins):
    info = json.loads(query('nitro-cli','describe-eif','--eif-path',str(path)))
    require(info.get('EifVersion') == 4 and info.get('CheckCRC') is True
            and info.get('IsSigned') is False, 'unexpected_eif')
    check_pcr(info, pins)


def running(old):
    items = json.loads(query('nitro-cli','describe-enclaves'))
    require(len(items) == 1, 'slot_changed')
    row = items[0]
    require(row.get('EnclaveID') and all(row.get(k) == v for k,v in old['enclave'].items()),
            'runtime_changed')
    check_pcr(row, old['measurements'])
    return row['EnclaveID']


def services(manifest):
    review = []
    keys = ('LoadState,ActiveState,UnitFileState,NeedDaemonReload,FragmentPath,DropInPaths,'
            'MainPID,Type,RemainAfterExit,ExecStart,ExecStop,Restart,Triggers,OnFailure')
    for name in (SHIM, PROXY, TIMER, HEALTH):
        data = query('systemctl','show',name,'--no-pager','--property='+keys)
        u = dict(line.split('=',1) for line in data.splitlines() if '=' in line)
        old = manifest['units'][name]
        paths = [u.get('FragmentPath')] + shlex.split(u.get('DropInPaths',''))
        require(u.get('LoadState') == 'loaded' and u.get('NeedDaemonReload') != 'yes'
                and paths == old['files'] and u.get('UnitFileState') == old['enabled'],
                'unit_configuration_changed')
        if name != HEALTH:
            require(u.get('ActiveState') == 'active', 'service_not_active')
        if name == SHIM:
            require(u.get('Type') == 'oneshot' and u.get('RemainAfterExit') == 'yes'
                    and str(START) in u.get('ExecStart','')
                    and 'terminate-enclave --enclave-name shim-production' in u.get('ExecStop',''),
                    'review_shim_start_stop')
        if name == PROXY:
            require(u.get('MainPID') == old['pid'] and old['pid'] not in ('0',None),
                    'gvproxy_process_changed')
        if name == TIMER:
            require(HEALTH in u.get('Triggers','').split(), 'timer_changed')
        if name == HEALTH and (u.get('Restart') != 'no' or u.get('OnFailure')):
            review.append('health_hooks')
    return review


def verify_backup(receipt):
    folder = Path(receipt['backupDir'])
    require(folder.parent == BASE and not folder.is_symlink() and folder.is_dir()
            and folder.stat().st_uid == os.geteuid() and not folder.stat().st_mode & 0o077,
            'backup_permissions')
    manifest = folder/'manifest.json'
    pin = receipt['manifestSha256']
    require(digest(manifest) == pin and (folder/'VERIFIED').read_text() == pin+'  manifest.json\n',
            'wrong_backup_manifest')
    data = json.loads(manifest.read_text())
    require(not data['review'] and len(data['files']) == receipt['filesVerified']
            and len(data['units']) == receipt['unitsVerified'], 'backup_incomplete')
    require(data['files'][str(LIVE)]['sha256'] == receipt['oldEifSha256']
            and str(START) in data['files'], 'old_pin_mismatch')
    for name, rec in data['files'].items():
        path = Path(name)
        require(path.is_absolute() and '..' not in path.parts, 'invalid_backup_path')
        saved = folder/'files'/path.relative_to('/')
        require(digest(saved) == rec['sha256'] and not saved.samefile(path), 'bad_backup_copy')
        require(digest(path) == rec['sha256'], 'live_file_changed')
        st = path.stat()
        require((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), st.st_size, st.st_mtime_ns)
                == tuple(rec[k] for k in ('uid','gid','mode','size','mtimeNs')),
                'live_file_metadata_changed')
    starter = START.read_text()
    require(re.findall(r'^EXPECTED=([0-9a-f]{64})$',starter,re.M) == [receipt['oldEifSha256']]
            and data['measurements']['PCR0'] in starter, 'rollback_launcher_not_pinned')
    describe(folder/'files'/LIVE.relative_to('/'), data['measurements'])
    return data


def stage(pins):
    # Read a bounded snapshot through one fd. Never give nitro-cli a user-writable path.
    with os.fdopen(os.open(str(UPLOAD),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as src:
        st = os.fstat(src.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_size == pins['size'], 'wrong_upload_size')
        raw = src.read(pins['size']+1)
    require(hashlib.sha256(raw).hexdigest() == pins['sha256'], 'wrong_upload_digest')
    require(shutil.disk_usage(str(BASE)).free > len(raw)+64*1048576, 'disk_space')
    folder = Path(tempfile.mkdtemp(prefix='noir-prepared-',dir=str(BASE)))
    put(folder/'candidate.eif',raw)
    describe(folder/'candidate.eif',pins['pcrs'])
    return folder


def rollback_branch(items, old, pins, candidate_id):
    # This is a simulation. An unidentified Enclave must never be terminated.
    if not items:
        return 'start_original_service'
    if len(items) == 1:
        row = items[0]
        if all(row.get(k)==v for k,v in old['enclave'].items()):
            p = row.get('Measurements',{})
            if all(p.get(k)==old['measurements'][k] for k in ('PCR0','PCR1','PCR2')):
                return 'keep_original'
            if (candidate_id and row.get('EnclaveID')==candidate_id and
                    all(p.get(k)==pins['pcrs'][k] for k in ('PCR0','PCR1','PCR2'))):
                return 'stop_confirmed_candidate_then_restore'
    return 'manual_review'


def prepare(receipt,pins):
    old = verify_backup(receipt)
    original_id = running(old)
    initial_review = services(old)
    review = initial_review.copy()
    folder = stage(pins)
    current = dict(old['enclave'],Measurements=old['measurements'],EnclaveID='old')
    trial = dict(old['enclave'],Measurements=pins['pcrs'],EnclaveID='trial')
    cases = [([], 'start_original_service'),([current],'keep_original'),
             ([trial],'stop_confirmed_candidate_then_restore'),
             ([dict(trial,EnclaveID='unknown')],'manual_review'),
             ([current,trial],'manual_review')]
    for items, action in cases:
        require(rollback_branch(items, old, pins, 'trial') == action, 'simulation_failed')
    tools = {name:bool(shutil.which(name)) for name in ('systemd-run','flock','curl')}
    if not all(tools.values()):
        review.append('review_recovery_tools')
    plan = dict(mode='offline_rehearsal',activationAuthorized=False,receipt=receipt,
                oldMeasurements=old['measurements'],candidate=pins,resources=old['enclave'],
                unchangedFiles=[str(LIVE),str(START)],keepRunning=PROXY,
                futureTrial=['pause_timer_and_drain_health','arm_and_verify_recovery_timer',
                             'stop_old_service_only','confirm_empty_slot','start_pinned_candidate',
                             'record_exact_id','check_runtime_pcr_tls_health_and_attestation'],
                recovery=['identify_slot','stop_only_confirmed_trial','confirm_empty_slot',
                          'start_original_service','check_original_pcr_tls_health','restore_timer'],
                review=review)
    require(services(old) == initial_review
            and running(old) == original_id, 'runtime_changed_during_rehearsal')
    put(folder/'plan.json',(json.dumps(plan,sort_keys=True,indent=2)+'\n').encode())
    return dict(phase='offline_rehearsal',action='STOP_AND_REVIEW',activationAuthorized=False,
                preparedDir=str(folder),planSha256=digest(folder/'plan.json'),
                backupFilesMatched=len(old['files']),candidateSha256=pins['sha256'],
                offlinePcrChecks=True,sameEnclaveRunning=True,rollbackCasesSimulated=len(cases),
                tools=tools,review=review)


def run(receipt,pins):
    os.umask(0o077)
    try:
        require(os.geteuid()==0,'root_required')
        result = prepare(receipt,pins)
        print(json.dumps(result,indent=2))
        return 2 if result['review'] else 0
    except (Halt, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            IndexError, AttributeError) as exc:
        reason = str(exc) if isinstance(exc,Halt) else type(exc).__name__
        print(json.dumps(dict(phase='preparation_incomplete',action='STOP_AND_REVIEW',reason=reason)))
        return 1


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]/'out'
    receipt = json.loads((root/'production-backup-receipt.json').read_text())
    candidate = root/'production-candidate'
    pins = json.loads((candidate/'comparison.json').read_text())
    pins['size'] = (candidate/'a/candidate.eif').stat().st_size
    require(pins['identicalBytes'] and digest(candidate/'a/candidate.eif') == pins['sha256']
            and digest(candidate/'b/candidate.eif') == pins['sha256'], 'local_candidate_changed')
    require(receipt['phase']=='backup_only' and receipt['sameEnclaveRunning']
            and receipt['backupCrc'] and receipt['backupPcrsMatch'] and not receipt['review'],
            'invalid_receipt')
    print("sudo python3 -I -B - <<'NOIR_PREPARE'")
    print(Path(__file__).read_text().split("if __name__ == '__main__':")[0])
    print("sys.exit(run(*json.loads("+repr(json.dumps([receipt,pins]))+")))")
    print('NOIR_PREPARE')
