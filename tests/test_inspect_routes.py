import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from build.eif import archive, pack
from scripts.inspect_routes import inspect, services


class ProductionInspection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.image = Path(temp.name) / 'shim-production.eif'

    def write(self, ramdisk):
        raw = pack([(1, b'linux'), (2, b'boot'), (5, b'{}'),
                    (3, b'init'), (3, ramdisk)])
        self.image.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def test_fixed_entrypoint_redaction_and_flags(self):
        startup = b"""#!/bin/sh
# ZIS_HUB=192.0.2.99:443
export ZIS_HUB='192.0.2.10:443' ZIS_HUB_TLS=hub.example.org
ZIS_HUB_NYM=secret
ZIS_TLS_EMAIL=secret@example.org
ZIS_BACKEND_TLS=$SECRET
gvforwarder -url vsock://3:1024/connect
exec /app/zero-indexer-shim --backend 192.0.2.20:443 --broadcast-only=true
"""
        pin = self.write(archive([], {
            './rootfs/app/start.sh': (0o755, startup),
            'rootfs/app/zero-indexer-shim': (0o755, b'shim'),
            'rootfs/app/config.key': (0o600, b'ZIS_HUB=192.0.2.99:443'),
            'env': (0o644, b'ZIS_TLS_DOMAIN=tee.example.org\nTOKEN=secret\n'),
        }))
        report = inspect(self.image, pin)
        self.assertTrue(report['matchesStartupPin'])
        self.assertEqual(report['staticAssignments']['rootfs/app/start.sh'], {
            'ZIS_HUB': ['192.0.2.10:443'], 'ZIS_HUB_TLS': ['hub.example.org'],
            'ZIS_HUB_NYM': ['present'], 'ZIS_BACKEND_TLS': ['unresolved'],
            'ZIS_BACKEND': ['192.0.2.20:443'], 'ZIS_BROADCAST_ONLY': ['true']})
        self.assertEqual(report['guestVsockHints'], ['vsock://3:1024/connect'])
        self.assertEqual(report['shimFileHashes'], [hashlib.sha256(b'shim').hexdigest()])
        self.assertNotIn('secret', json.dumps(report).lower())
        self.assertEqual(hashlib.sha256(self.image.read_bytes()).hexdigest(), pin)

    def test_pin_mismatch_and_malformed_ramdisk(self):
        pin = self.write(b'070701')
        report = inspect(self.image, '0'*64)
        self.assertFalse(report['matchesStartupPin'])
        self.assertNotIn('staticAssignments', report)
        with self.assertRaises(ValueError):
            inspect(self.image, pin)

    @patch('scripts.inspect_routes.subprocess.check_output')
    def test_only_unit_status_and_vsock_hints(self, read):
        read.return_value = 'ActiveState=active\nExecStart=gvproxy -listen vsock://:1024 --key secret\n'
        state = services()
        self.assertEqual(state['hostVsockHints'], ['vsock://:1024'])
        self.assertNotIn('secret', json.dumps(state))
        for call in read.call_args_list:
            self.assertEqual(call[0][0][:2], ['/usr/bin/systemctl','show'])
