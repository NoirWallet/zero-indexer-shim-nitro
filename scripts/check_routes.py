"""Compare measured configuration to the build recipe and an optional host snapshot."""
import argparse
import hashlib
import json
from pathlib import Path

from build.eif import settings
from scripts.inspect_routes import inspect


def compare_assignments(snapshot, actual):
    """Allow the original eleven settings plus native attestation only."""
    sources = snapshot['staticAssignments']
    env = sources['rootfs/app/shim.env']
    if snapshot['matchesStartupPin'] is not True:
        raise ValueError('operator snapshot failed its own startup hash check')
    if any(v for k, v in sources.items() if k != 'rootfs/app/shim.env'):
        raise ValueError('multiple sources of configuration require manual review')
    if any(len(v) != 1 or v[0] == 'unresolved' for v in env.values()):
        raise ValueError('ambiguous production configuration')
    key = 'ZIS_NITRO_ATTESTATION'
    if key in env or actual != {**env, key: ['true']}:
        raise ValueError('unexpected difference from production settings')
    return {'unchanged': sorted(env), 'added': {key: 'true'},
            'observedEifSha256': snapshot['eifSha256']}


def check(folder, snapshot=None):
    cfg = json.loads((folder/'config.json').read_text())
    expected = settings(cfg)
    report = json.loads((folder/'measurements.json').read_text())
    if report['configuration'] != cfg:
        raise ValueError('build configuration mismatch')
    hashes = report['sha256']
    actual = inspect(folder/'candidate.eif', hashes['candidate.eif'])
    if not actual['matchesStartupPin']:
        raise ValueError('candidate file digest mismatch')
    env_digest = hashlib.sha256(expected).hexdigest()
    if actual.get('shimEnvSha256') != env_digest or hashes['shim.env'] != env_digest:
        raise ValueError('measured environment differs from build configuration')
    if actual.get('shimFileHashes') != [hashes['shim']]:
        raise ValueError('measured Shim differs from build record')
    result = {'stage':cfg['stage'], 'candidateSha256':actual['eifSha256'],
              'shimSha256':hashes['shim'], 'shimEnvSha256':env_digest}
    if snapshot is not None:
        if cfg['stage'] != 'production':
            raise ValueError('production comparison requires production stage')
        result['staticSettings'] = compare_assignments(
            snapshot, actual['staticAssignments']['rootfs/shim.env'])
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--observed', type=Path)
    args = parser.parse_args()
    observation = json.loads(args.observed.read_text()) if args.observed else None
    print(json.dumps(check(args.folder, observation), indent=2))
