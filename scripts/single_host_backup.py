"""Snapshot the existing host. This program never activates or restores a service."""
import datetime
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

LIVE = Path('/opt/zero-indexer/shim-production.eif')
START = Path('/usr/local/sbin/noir-enclave-start.sh')
BASE = Path('/opt')
UNITS = ('noir-shim.service', 'noir-gvproxy.service', 'noir-shim-health.timer',
         'noir-shim-health.service')
PROPS = ('LoadState,ActiveState,FragmentPath,DropInPaths,UnitFileState,NeedDaemonReload,'
         'EnvironmentFiles,OnFailure,Triggers,MainPID')


class Stop(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def read(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL,
                                   universal_newlines=True, timeout=30)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def runtime(expected):
    rows = json.loads(read('nitro-cli', 'describe-enclaves'))
    require(len(rows) == 1, 'enclave_count_changed')
    row = rows[0]
    require(all(row.get(k) == v for k,v in expected['enclave'].items()), 'enclave_changed')
    check_pcr(row, expected)
    require(row.get('EnclaveID'), 'missing_id')
    return row['EnclaveID']


def check_pcr(row, expected):
    old = expected['runtimeAndFileMeasurements']
    require(all(row['Measurements'].get(k) == old[k] for k in ('PCR0','PCR1','PCR2')),
            'old_pcr_mismatch')


def inventory():
    paths, units, review = {LIVE,START}, {}, set()
    for name in UNITS:
        data = read('systemctl','show',name,'--no-pager','--property='+PROPS)
        u = dict(line.split('=',1) for line in data.splitlines() if '=' in line)
        require(u.get('LoadState') == 'loaded' and u.get('FragmentPath'), 'missing_unit')
        require(u.get('NeedDaemonReload') != 'yes', 'unit_changed_on_disk')
        if name != UNITS[3]:
            require(u.get('ActiveState') == 'active', 'service_or_timer_inactive')
        if name == UNITS[2]:
            require(UNITS[3] in u.get('Triggers','').split(), 'health_timer_changed')
        if u.get('EnvironmentFiles'):
            review.add('external_environment_files_not_copied')
        if u.get('OnFailure'):
            review.add('on_failure_hook')
        files = [u['FragmentPath']] + shlex.split(u.get('DropInPaths',''))
        units[name] = dict(files=files,enabled=u.get('UnitFileState','unknown'))
        if name == UNITS[1]:
            units[name]['pid'] = u.get('MainPID')
        for f in files:
            p = Path(f)
            require(p.is_absolute() and '..' not in p.parts and not p.is_symlink()
                    and p.is_file() and p.stat().st_size <= 1024*1024, 'unsupported_unit_path')
            paths.add(p)
            text = p.read_text(errors='replace')
            if name == UNITS[3] and re.search(r'\b(restart|stop|terminate-enclave|run-enclave|reboot)\b', text):
                review.add('review_health_unit_actions')
            # Only local Noir helpers explicitly referenced by a unit. No sourcing.
            for helper in re.findall(r'/usr/local/(?:s?bin)/noir-[a-zA-Z0-9_-]+[.]sh\b',text):
                paths.add(Path(helper))
    for path in paths - {LIVE}:
        if path.suffix != '.sh':
            continue
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 1024*1024,
                'review_local_helper')
        text = path.read_text(errors='replace')
        if path != START and re.search(r'\b(restart|stop|terminate-enclave|run-enclave|reboot)\b',text):
            review.add('review_helper_actions')
        if re.search(r'(?m)^\s*(?:source|\.)\s|--?config(?:=|\s)',text):
            review.add('check_external_helper_config')
    return paths, units, sorted(review)


def info(path):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and path.is_absolute() and '..' not in path.parts,
            'expected_regular_file')
    return dict(uid=st.st_uid,gid=st.st_gid,mode=stat.S_IMODE(st.st_mode),
                size=st.st_size,mtimeNs=st.st_mtime_ns)


def copy_checked(path, folder):
    original = info(path)
    dest = folder/'files'/path.relative_to('/')
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open('rb') as f, dest.open('xb') as out:
        shutil.copyfileobj(f,out,1024*1024)
        out.flush()
        os.fsync(out.fileno())
    digest = sha(dest)
    require(info(path) == original and sha(path) == digest, 'source_changed_or_bad_copy')
    return dict(original,sha256=digest)


def write_new(path, text):
    with path.open('x') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def backup(expected):
    require(not BASE.is_symlink() and BASE.is_dir(), 'unexpected_backup_parent')
    old_id = runtime(expected)
    paths, units, review = inventory()
    sizes = {p:info(p)['size'] for p in paths}
    require(shutil.disk_usage(str(BASE)).free > sum(sizes.values()) + 64*1024*1024,
            'insufficient_backup_space')
    pin = expected['startupExpectedSha256']
    require(sha(LIVE) == pin, 'old_eif_hash_mismatch')
    start = START.read_text()
    require(re.findall(r'^EXPECTED=([0-9a-f]{64})$',start,re.M) == [pin]
            and expected['runtimeAndFileMeasurements']['PCR0'] in start, 'startup_pin_mismatch')
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    dest = Path(tempfile.mkdtemp(dir=str(BASE),prefix='noir-rollback-'+stamp+'-'))
    files = {str(p):copy_checked(p,dest) for p in sorted(paths)}
    old_copy = dest/'files'/LIVE.relative_to('/')
    require(files[str(LIVE)]['sha256'] == pin, 'old_eif_changed')
    require((dest/'files'/START.relative_to('/')).read_text() == start,'startup_changed')
    desc = json.loads(read('nitro-cli','describe-eif','--eif-path',str(old_copy)))
    require(desc.get('CheckCRC') is True and desc.get('EifVersion') == 4, 'old_copy_crc_failed')
    check_pcr(desc,expected)
    metadata = dict(createdUTC=stamp,files=files,units=units,review=review,
                    priorForwardingObservation=expected.get('priorForwardingObservation'),
                    enclave=expected['enclave'],measurements=expected['runtimeAndFileMeasurements'])
    manifest = dest/'manifest.json'
    write_new(manifest,json.dumps(metadata,indent=2,sort_keys=True)+'\n')
    manifest_hash = sha(manifest)
    require(json.loads(manifest.read_text()) == metadata,'manifest_changed')
    require(inventory() == (paths,units,review), 'units_changed')
    for p in paths:
        record = files[str(p)]
        require(sha(p) == record['sha256'] and info(p) == {k:v for k,v in record.items() if k!='sha256'},
                'source_changed')
    require(runtime(expected) == old_id,'enclave_replaced')
    # Publish a completion marker only after the offline and live checks.
    write_new(dest/'VERIFIED',manifest_hash+'  manifest.json\n')
    return dict(phase='backup_only',action='STOP_AND_REVIEW',backupDir=str(dest),
                filesVerified=len(files),unitsVerified=len(units),manifestSha256=manifest_hash,
                oldEifSha256=pin,backupCrc=True,backupPcrsMatch=True,
                sameEnclaveRunning=True,review=review)


def run(expected):
    os.umask(0o077)
    try:
        require(os.geteuid()==0,'root_required')
        result = backup(expected)
        print(json.dumps(result,indent=2))
        return 2 if result['review'] else 0
    except (Stop, OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as exc:
        reason = str(exc) if isinstance(exc, Stop) else type(exc).__name__
        print(json.dumps(dict(phase='backup_incomplete',action='STOP_AND_REVIEW',reason=reason)))
        return 1


if __name__ == '__main__':
    # Generate the self-contained pasteable command locally without touching EC2.
    root = Path(__file__).resolve().parents[1]
    snapshot = json.loads((root/'out/production-observation.json').read_text())
    expected = {k:snapshot[k] for k in ('enclave','startupExpectedSha256','runtimeAndFileMeasurements')}
    expected['priorForwardingObservation'] = dict(tcp443='192.168.127.2:8080',
        guestVsock=snapshot['guestVsockHints'],hostVsock=snapshot['services']['hostVsockHints'])
    body = Path(__file__).read_text().split("if __name__ == '__main__':")[0]
    print("sudo python3 -I -B - <<'NOIR_BACKUP'")
    print(body)
    print("sys.exit(run(json.loads(r'''"+json.dumps(expected,indent=2)+"''')))")
    print("NOIR_BACKUP")
