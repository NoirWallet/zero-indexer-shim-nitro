"""Deterministic unsigned x86_64 EIF v4. See AWS image-format 0.8.1 defs and utils.
Use the independent nitro-cli reader as a mandatory check before publishing.
"""
import hashlib
import ipaddress
import json
import re
import struct
import sys
import zlib
from pathlib import Path

FIELDS = {'stage', 'domain', 'hub', 'hubTls', 'backend', 'backendTls'}
PRODUCTION = 'tee.zknoir.com'


def settings(cfg):
    if set(cfg) not in (FIELDS, FIELDS | {'listen'}) or not all(isinstance(v, str) for v in cfg.values()):
        raise ValueError('unexpected or missing configuration fields')
    stage = cfg['stage']
    if stage not in ('lab', 'staging', 'test', 'production'):
        raise ValueError('unknown deployment stage')
    if (stage == 'production') != (cfg['domain'] == PRODUCTION):
        raise ValueError('production hostname and stage disagree')
    for key in ('domain', 'hubTls', 'backendTls'):
        name = cfg[key]
        if (len(name) > 253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', name)
                or (stage == 'lab') != name.endswith('.invalid')):
            raise ValueError('invalid DNS name for ' + key)
    for key in ('hub', 'backend'):
        address, port = cfg[key].split(':')
        ip = ipaddress.IPv4Address(address)
        if not re.fullmatch('[1-9][0-9]{0,4}', port) or int(port) > 65535:
            raise ValueError('invalid port')
        if stage == 'lab' and ip not in ipaddress.ip_network('192.0.2.0/24'):
            raise ValueError('lab requires TEST-NET-1')
        if stage != 'lab' and (ip.is_unspecified or ip.is_multicast or ip.is_loopback or ip.is_link_local
                               or any(ip in ipaddress.ip_network(net) for net in
                                      ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24'))):
            raise ValueError('invalid route for ' + key)
    # Keep the original lab fixture reproducible. On the dedicated host gvproxy
    # maps public TCP 443 to the existing in-enclave rustls listener on 8080.
    listen = '0.0.0.0:443' if stage == 'lab' else '0.0.0.0:8080'
    if cfg.get('listen', listen) != listen:
        raise ValueError('listen address disagrees with the port forwarding configuration')
    items = dict(LISTEN=listen, TLS_DOMAIN=cfg['domain'],
                 TLS_PRODUCTION=str(stage in ('production', 'test')).lower(),
                 BACKEND=cfg['backend'], BACKEND_TLS=cfg['backendTls'],
                 HUB=cfg['hub'], HUB_TLS=cfg['hubTls'], REQUIRE_DIVERSION='true',
                 BROADCAST_ONLY='true', NITRO_ATTESTATION='true',
                 CAUTION_ATTESTATION='false', DIAG='false')
    return ''.join(f'ZIS_{k}={v}\n' for k, v in sorted(items.items())).encode()


def archive(dirs, files):
    """Uncompressed Linux newc with fixed modes, inode order, owners and timestamps."""
    buf = bytearray()
    entries = {p: (0o40755, b'') for p in dirs}
    entries.update({p: (0o100000 | mode, body) for p, (mode, body) in files.items()})
    for ino, path in enumerate(sorted(entries) + ['TRAILER!!!'], 1):
        mode, data = entries.get(path, (0, b''))
        name = path.encode('ascii') + b'\0'
        fields = (ino, mode, 0, 0, 1, 1, len(data), 0, 0, 0, 0, len(name), 0)
        buf.extend(b'070701' + ''.join(f'{x:08x}' for x in fields).encode() + name)
        buf.extend(bytes(-len(buf) % 4))
        buf.extend(data)
        buf.extend(bytes(-len(buf) % 4))
    return bytes(buf) + bytes(-len(buf) % 512)


def pack(sections):
    offsets, sizes, body = [0]*32, [0]*32, bytearray()
    for i, (kind, data) in enumerate(sections):
        offsets[i], sizes[i] = 548 + len(body), len(data)
        body.extend(struct.pack('>HHQ', kind, 0, len(data)) + data)
    head = struct.pack('>4sHHQQHH32Q32QI', b'.eif', 4, 0, 1 << 30, 2, 0,
                       len(sections), *offsets, *sizes, 0)
    crc = zlib.crc32(body, zlib.crc32(head))
    return head + struct.pack('>I', crc) + body


def pcr(data):
    return hashlib.sha384(bytes(48) + hashlib.sha384(data).digest()).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(blobs, binaries, config, out):
    cfg = json.loads(config.read_text())
    env = settings(cfg)
    kernel = (blobs/'bzImage').read_bytes()
    cmdline = (blobs/'cmdline').read_bytes().strip()
    boot = archive(['dev'], {f: (0o755, (blobs/f).read_bytes()) for f in ('init', 'nsm.ko')})
    files = {'cmd': (0o644, b'/launch\n'), 'env': (0o644, b'LANG=C\n'),
             'rootfs/shim.env': (0o400, env),
             'rootfs/etc/resolv.conf': (0o644, b'nameserver 192.168.127.1\n')}
    for name in ('shim', 'launch', 'gvforwarder'):
        data = (binaries/name).read_bytes()
        if data[:6] != b'\x7fELF\x02\x01' or data[18:20] != b'\x3e\x00':
            raise ValueError('not an amd64 Linux ELF')
        files['rootfs/'+name] = (0o755, data)
    dirs = ['rootfs'] + ['rootfs/'+d for d in ('dev','etc','proc','run','sys','tmp','var')]
    app = archive(dirs, files)
    meta = dict(ImageName='noir-shim', ImageVersion='0.3.0-nitro',
                BuildMetadata=dict(BuildTime='1970-01-01T00:00:01Z', BuildTool='noir-eif',
                                   BuildToolVersion='1', OperatingSystem='Linux',
                                   KernelVersion='4.14.256-209.484.amzn2.x86_64'),
                DockerInfo=None, CustomMetadata=None)
    metadata = json.dumps(meta, sort_keys=True, separators=(',', ':')).encode()
    image = pack([(1, kernel), (2, cmdline), (5, metadata), (3, boot), (3, app)])
    out.mkdir(parents=True, exist_ok=False)
    eif = out/'candidate.eif'
    eif.write_bytes(image)
    (out/'shim.env').write_bytes(env)
    base = kernel + cmdline + boot
    pcrs = dict(PCR0=pcr(base+app), PCR1=pcr(base), PCR2=pcr(app))
    inputs = [blobs/f for f in ('bzImage','cmdline','init','nsm.ko')]
    inputs += [binaries/f for f in ('shim','launch','gvforwarder','gvproxy')]
    report = dict(pcrs=pcrs, sha256={p.name: sha(p) for p in inputs+[eif,out/'shim.env']},
                  configuration=cfg, architecture='x86_64', compression='none')
    (out/'measurements.json').write_text(json.dumps(report, indent=2, sort_keys=True)+'\n')


if __name__ == '__main__':
    if sys.argv[1] == 'validate':
        settings(json.loads(Path(sys.argv[2]).read_text()))
    else:
        build(*map(Path, sys.argv[1:]))
