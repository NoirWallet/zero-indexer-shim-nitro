"""Read-only checks for the existing single-Enclave host. Run using python3 -I -B."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

LIVE = Path('/opt/zero-indexer/shim-production.eif')
START = Path('/usr/local/sbin/noir-enclave-start.sh')
PROXY = 'noir-gvproxy.service'
HEALTH = 'noir-shim-health.service'
TIMER = 'noir-shim-health.timer'
SHIM = 'noir-shim.service'


def query(*args):
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL,
                                       timeout=15, universal_newlines=True)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ''


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def unit(name):
    fields = ('LoadState,ActiveState,SubState,Result,UnitFileState,MainPID,ExecStart,Restart,'
              'OnFailure,Triggers,ExecMainCode,ExecMainStatus,ExecMainExitTimestampMonotonic')
    data = query('systemctl', 'show', name, '--no-pager', '--property='+fields)
    return dict(line.split('=', 1) for line in data.splitlines() if '=' in line)


def health_hints(info):
    # Only report categories. Never source an installed script or echo arguments.
    invocation = info.get('ExecStart', '')
    text = invocation
    count = 0
    for filename in set(re.findall(r'/usr/local/(?:s?bin)/noir-[a-zA-Z0-9_-]+[.]sh\b', invocation)):
        f = Path(filename)
        if f.is_file() and not f.is_symlink() and f.stat().st_size <= 131072:
            text += '\n' + f.read_text(errors='replace')
            count += 1
    return dict(localScriptsRead=count, checksHealthz='/healthz' in text,
                restartOrStopMentioned=bool(re.search(
                    r'\b(?:restart|try-restart|stop|terminate-enclave|run-enclave|reboot)\b', text)),
                onFailureConfigured=bool(info.get('OnFailure')))


def completed_health():
    """Observe only. Do not trigger, stop or reset the timer or service."""
    info = unit(HEALTH)
    for _ in range(15):
        if info.get('ActiveState') not in ('activating', 'deactivating'):
            break
        time.sleep(1)
        info = unit(HEALTH)
    return info


def health_report():
    info = completed_health()
    exit_time = info.get('ExecMainExitTimestampMonotonic', '')
    ok = (info.get('ActiveState') == 'inactive' and info.get('SubState') == 'dead'
          and info.get('Result') == 'success' and info.get('ExecMainCode') == '1'
          and info.get('ExecMainStatus') == '0' and exit_time.isdigit() and int(exit_time) > 0)
    fields = ('ActiveState', 'SubState', 'Result', 'ExecMainCode', 'ExecMainStatus')
    summary = {key: info[key] for key in fields if re.fullmatch('[a-zA-Z0-9_-]+', info.get(key, ''))}
    summary['completedSuccessfully'] = ok
    summary['timerActive'] = unit(TIMER).get('ActiveState') == 'active'
    return summary


def forward_status(rules):
    if not isinstance(rules, list):
        return 'unknown'
    entries = [r for r in rules if isinstance(r, dict)
               and str(r.get('local', '')).endswith(':443')
               and r.get('protocol', 'tcp') in ('', 'tcp')]
    if len(entries) != 1:
        return 'absent_or_ambiguous'
    return ('guest_192.168.127.2_8080' if entries[0].get('remote') == '192.168.127.2:8080'
            else 'different_target')


def proxy_mapping(pid):
    # Query only gvproxy's own listening Unix sockets. No public HTTPS or vsock call.
    if not re.fullmatch(r'[1-9][0-9]*', pid):
        return 'unknown'
    proc = Path('/proc') / pid
    try:
        if not (proc/'exe').resolve().name.startswith('gvproxy'):
            return 'unknown'
        sockets = set()
        for fd in (proc/'fd').iterdir():
            try:
                target = os.readlink(str(fd))
            except OSError:
                continue
            if target.startswith('socket:['):
                sockets.add(target[8:-1])
        for line in (proc/'net/unix').read_text().splitlines():
            row = line.split(maxsplit=7)
            if (len(row) != 8 or row[6] not in sockets or row[3] != '00010000'
                    or row[4] != '0001' or not row[7].startswith('/')):
                continue
            sock = Path(row[7])
            if not sock.is_socket():
                continue
            payload = query('curl', '-q', '--noproxy', '*', '--fail', '--silent',
                            '--max-time', '3', '--max-filesize', '65536',
                            '--unix-socket', str(sock), 'http://localhost/services/forwarder/all')
            if payload:
                try:
                    return forward_status(json.loads(payload))
                except ValueError:
                    continue
    except OSError:
        pass
    return 'unknown'


def preflight(expected):
    version = re.search(r'\b[0-9]+[.][0-9]+[.][0-9]+\b', query('nitro-cli', '--version'))
    units = {name: unit(name) for name in (SHIM, PROXY, TIMER)}
    units[HEALTH] = completed_health()
    summary = {name:{k:val for k,val in info.items() if k in
               ('LoadState','ActiveState','SubState','Result','UnitFileState','Restart')
               and re.fullmatch('[a-zA-Z_-]+', val)} for name,info in units.items()}
    live = json.loads(query('nitro-cli', 'describe-enclaves'))
    if not isinstance(live, list):
        raise ValueError('unexpected CLI response')
    old = expected['enclave']
    matches = len(live) == 1 and all(live[0].get(k) == old[k] for k in
          ('EnclaveName','EnclaveCID','NumberOfCPUs','MemoryMiB','State','Flags'))
    pcrs = expected['runtimeAndFileMeasurements']
    pcr_match = matches and all(live[0].get('Measurements',{}).get(k) == pcrs[k]
                                for k in ('PCR0','PCR1','PCR2'))
    startup = START.read_text()
    digest = sha(LIVE)
    pins_match = (digest == expected['startupExpectedSha256']
                  and re.findall(r'^EXPECTED=([0-9a-f]{64})$',startup,re.M)==[digest]
                  and pcrs['PCR0'] in startup)
    forwarding = proxy_mapping(units[PROXY].get('MainPID',''))
    problems = []
    if not matches or not pcr_match or not pins_match:
        problems.append('production_identity_changed')
    if not all(units[u].get('ActiveState') == 'active' for u in (SHIM, PROXY, TIMER)):
        problems.append('check_services')
    if units[HEALTH].get('ActiveState') != 'inactive' or units[HEALTH].get('Result') != 'success':
        problems.append('check_health_job')
    if forwarding != 'guest_192.168.127.2_8080':
        problems.append('review_443_mapping')
    if not START.is_file() or START.is_symlink() or LIVE.is_symlink():
        problems.append('review_file_layout')
    free = shutil.disk_usage(str(LIVE.parent)).free
    if free < LIVE.stat().st_size + expected['candidateBytes']:
        problems.append('insufficient_space_for_backup_and_candidate')
    return dict(phase='read_only',cliVersion=version[0] if version else 'unknown',
                freeMiB=free//1048576,oldFileAndPinsMatch=pins_match,oldRuntimeMatches=matches,
                oldPcrsMatch=pcr_match,units=summary,healthHints=health_hints(units[HEALTH]),
                timerTargetsHealth=HEALTH in units[TIMER].get('Triggers','').split(),
                tcp443=forwarding,review=problems,action='STOP_AND_REVIEW')


def candidate(path, expected):
    if (not path.is_file() or path.is_symlink() or path.resolve() == LIVE.resolve()
            or path.stat().st_size != expected['candidateBytes'] or sha(path) != expected['sha256']):
        raise ValueError('unexpected candidate')
    info = json.loads(query('nitro-cli','describe-eif','--eif-path',str(path)))
    if (info.get('EifVersion') != 4 or info.get('CheckCRC') is not True
            or info.get('IsSigned') is not False
            or any(info.get('Measurements',{}).get(k) != expected['pcrs'][k]
                   for k in ('PCR0','PCR1','PCR2')) or sha(path) != expected['sha256']):
        raise ValueError('unexpected candidate measurements')
    return dict(phase='offline_candidate_only',sha256=expected['sha256'],
                filePcrsMatch=True,crc=True,action='STOP_AND_REVIEW')


def run(expected):
    try:
        if len(sys.argv) == 1:
            status = preflight(expected)
        elif len(sys.argv) == 2:
            status = candidate(Path(sys.argv[1]), expected)
            health = health_report()
            status['health'] = health
            status['review'] = []
            if not health['completedSuccessfully']:
                status['review'].append('check_health_job')
            if not health['timerActive']:
                status['review'].append('check_health_timer')
        else:
            raise ValueError('unexpected arguments')
        print(json.dumps(status,indent=2,sort_keys=True))
        return 2 if status.get('review') else 0
    except (ValueError, KeyError, OSError, TypeError, AttributeError):
        print('Inspection incomplete. Stop here. No switch requested.')
        return 1


if __name__ == '__main__':
    # The pasteable server command embeds only the expected hashes and identity.
    root = Path(__file__).resolve().parents[1]/'out'
    folder = root/'production-candidate'
    expected = json.loads((root/'production-observation.json').read_text())
    expected.update(json.loads((folder/'comparison.json').read_text()))
    expected['candidateBytes'] = (folder/'a/candidate.eif').stat().st_size
    sys.exit(run(expected))
