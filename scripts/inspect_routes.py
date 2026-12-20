#!/usr/bin/env python3
"""Read a local, hash-pinned Nitro v4 EIF. Never execute or extract its contents."""
import hashlib
import ipaddress
import json
import mmap
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys

EIF = Path('/opt/zero-indexer/shim-production.eif')
START = Path('/usr/local/sbin/noir-enclave-start.sh')
ADDRESSES = {'LISTEN', 'HUB', 'BACKEND'}
NAMES = {'HUB_TLS', 'BACKEND_TLS', 'TLS_DOMAIN'}
FLAGS = {'TLS_PRODUCTION', 'BROADCAST_ONLY', 'REQUIRE_DIVERSION',
         'CAUTION_ATTESTATION', 'NITRO_ATTESTATION', 'DIAG'}
KEYS = ADDRESSES | NAMES | FLAGS | {'HUB_NYM'}


def safe_value(key, value):
    if key in FLAGS and value in ('true', 'false'):
        return value
    if key in NAMES and len(value) <= 253 and re.fullmatch(
            r'(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}', value):
        return value
    if key in ADDRESSES and re.fullmatch(r'[0-9.]+:[0-9]{1,5}', value):
        ip, port = value.split(':')
        try:
            if 1 <= int(port) <= 65535 and str(ipaddress.IPv4Address(ip)) == ip:
                return value
        except ValueError:
            pass
    if key == 'HUB_NYM':
        return 'present' if value else 'empty'
    return 'unresolved'


def literals(text):
    # Keep all distinct assignments. Do not try to interpret shell control flow.
    found = {}
    for line in text.replace('\\\n', ' ').splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        for pos, word in enumerate(words):
            name, sep, value = word.partition('=')
            if name.startswith('ZIS_') and sep:
                key = name[4:]
            elif name.startswith('--'):
                key = name[2:].upper().replace('-', '_')
                if not sep:
                    value = words[pos+1] if pos+1 < len(words) else ''
            else:
                continue
            if key in KEYS:
                found.setdefault('ZIS_'+key, set()).add(safe_value(key, value))
    return {k: sorted(v) for k, v in found.items()}


def members(buf, base, limit):
    # AWS LinuxKit kernel+initrd-nogz uses newc. No archive paths reach the OS.
    pos = base
    while pos < limit:
        if buf[pos:pos+6] not in (b'070701', b'070702') or pos+110 > limit:
            raise ValueError('unsupported ramdisk')
        mode = int(buf[pos+14:pos+22], 16)
        size = int(buf[pos+54:pos+62], 16)
        n = int(buf[pos+94:pos+102], 16)
        pos += 110
        if not 1 <= n <= 4096 or pos+n > limit or buf[pos+n-1] != 0:
            raise ValueError('bad name')
        name = buf[pos:pos+n-1].lstrip(b'/')
        if name.startswith(b'./'):
            name = name[2:]
        data = base + ((pos+n-base+3) & ~3)
        end = data+size
        if end > limit:
            raise ValueError('bad size')
        pos = base + ((end-base+3) & ~3)
        if name == b'TRAILER!!!':
            return
        if mode & 0o170000 == 0o100000:
            yield name, data, end


def inspect(image, expected):
    with image.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as buf:
        digest = hashlib.sha256(buf).hexdigest()
        result = {'eifSha256': digest, 'matchesStartupPin': digest == expected}
        if digest != expected:
            return result
        if len(buf) < 548 or buf[:6] != b'.eif\x00\x04':
            raise ValueError('not v4')
        count = struct.unpack_from('>H', buf, 26)[0]
        if not 1 <= count <= 32:
            raise ValueError('invalid count')
        disks = []
        for offset in struct.unpack_from('>'+str(count)+'Q', buf, 28):
            if not 548 <= offset <= len(buf)-12:
                raise ValueError('invalid offset')
            kind, _, length = struct.unpack_from('>HHQ', buf, offset)
            if offset+12+length > len(buf):
                raise ValueError('invalid section')
            if kind == 3:
                disks.append((offset+12, offset+12+length))
        if len(disks) != 2:
            raise ValueError('unexpected ramdisk count')
        sources = result['staticAssignments'] = {}
        for name, start, end in members(buf, *disks[1]):
            if name.rsplit(b'/', 1)[-1] in (b'zero-indexer-shim', b'shim'):
                result.setdefault('shimFileHashes', []).append(hashlib.sha256(memoryview(buf)[start:end]).hexdigest())
            if name not in (b'cmd', b'env', b'rootfs/app/start.sh', b'rootfs/app/.env',
                            b'rootfs/app/shim.env', b'rootfs/shim.env') or end-start > 262144:
                continue
            label = name.decode('ascii')
            if label in sources:
                raise ValueError('ambiguous duplicate')
            if name == b'rootfs/shim.env':
                result['shimEnvSha256'] = hashlib.sha256(buf[start:end]).hexdigest()
            text = buf[start:end].decode('utf8')
            sources[label] = literals(text)
            if name == b'rootfs/app/start.sh':
                result['guestVsockHints'] = vsock_hints(text)
        return result


def vsock_hints(text):
    return sorted(set(re.findall(r'vsock://[0-9]{0,10}:[0-9]{1,5}(?:/connect)?\b', text)))


def services():
    state = {}
    for unit in ('noir-gvproxy.service', 'noir-shim.service', 'noir-shim-health.timer'):
        try:
            output = subprocess.check_output(
                ['/usr/bin/systemctl', 'show', unit, '--no-pager', '-p', 'ActiveState', '-p', 'ExecStart'],
                stderr=subprocess.DEVNULL, text=True, timeout=4)
        except (OSError, subprocess.SubprocessError):
            state[unit] = 'unavailable'
            continue
        match = re.search(r'^ActiveState=(active|inactive|failed|activating|deactivating)$', output, re.M)
        state[unit] = match[1] if match else 'unknown'
        if unit == 'noir-gvproxy.service':
            state['hostVsockHints'] = vsock_hints(output)
    return state


def main():
    pins = re.findall(r'^EXPECTED=([0-9a-f]{64})$', START.read_text(), re.M)
    if len(pins) != 1:
        raise ValueError('missing pin')
    report = inspect(EIF, pins[0])
    report['systemd'] = services()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report['matchesStartupPin'] else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, struct.error, OverflowError):
        sys.exit('Cannot inspect this EIF or its startup pin. Do not send the raw image or scripts.')
