"""Check two untrusted CI artifacts without running any downloaded executable."""
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess

from build.eif import pack, pcr, sha
from build.provenance import INPUTS
from scripts.check_routes import check
from scripts.compare import compare

ROOT = Path(__file__).resolve().parents[1]
CONFIG = 'config/production.json'


def measurements(image):
    """Re-read our unsigned v4 format, including lengths, offsets and CRC."""
    if len(image) < 548 or image[:8] != b'.eif\x00\x04\x00\x00':
        raise ValueError('expected an x86_64 EIF v4 image')
    sections = []
    cursor = 548
    for expected in (1, 2, 5, 3, 3):
        if cursor + 12 > len(image):
            raise ValueError('missing section')
        kind, flags, size = struct.unpack_from('>HHQ', image, cursor)
        cursor += 12
        if kind != expected or flags or not size or size > len(image) - cursor:
            raise ValueError('invalid section')
        sections.append((kind, image[cursor:cursor+size]))
        cursor += size
    if cursor != len(image) or pack(sections) != image:
        raise ValueError('unexpected EIF header, CRC or trailing data')
    kernel, cmdline, _, init, app = (data for _, data in sections)
    base = kernel + cmdline + init
    return dict(PCR0=pcr(base+app), PCR1=pcr(base), PCR2=pcr(app))


def validate(folder, root, commit, profile):
    inputs = json.loads((folder/'inputs.json').read_text())
    desc = json.loads((folder/'describe.json').read_text())
    if (not re.fullmatch('[0-9a-f]{40}', commit) or inputs['deploymentCommit'] != commit
            or inputs['profile'] != profile or inputs['nitroCli'] != '1.5.4'):
        raise ValueError('wrong commit, build profile or Nitro CLI')
    if inputs['inputs'] != {name: sha(root/name) for name in INPUTS}:
        raise ValueError('build input hash mismatch')
    if inputs['configHash'] != sha(root/CONFIG) or inputs['configHash'] != sha(folder/'config.json'):
        raise ValueError('configuration differs from the checkout')
    if desc['CheckCRC'] is not True or desc['EifVersion'] != 4 or desc['IsSigned'] is not False:
        raise ValueError('unexpected describe-eif result')
    pcrs = measurements((folder/'candidate.eif').read_bytes())
    if any(desc['Measurements'].get(key) != value for key, value in pcrs.items()):
        raise ValueError('EIF does not match reported PCRs')
    if check(folder)['stage'] != 'production':
        raise ValueError('unexpected embedded routing configuration')


def review(directory, root, commit, profile):
    first, second = directory/'a', directory/'b'
    for folder in (first, second):
        validate(folder, root, commit, profile)
    report = compare(first, second)
    if (first/'candidate.eif').read_bytes() != (second/'candidate.eif').read_bytes():
        raise ValueError('EIF bytes differ')
    return report


def main():
    commit = subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip()
    if subprocess.check_output(['git','status','--porcelain'], cwd=ROOT):
        raise SystemExit('comparison requires a clean checkout')
    if commit != os.environ['GITHUB_SHA'] or os.environ['GITHUB_REF'] != 'refs/heads/main':
        raise SystemExit('checkout differs from main workflow commit')
    directory = ROOT/'out/check'
    report = review(directory, ROOT, commit, 'stagex')
    repository = os.environ['GITHUB_REPOSITORY']
    if not re.fullmatch(r'[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+', repository):
        raise SystemExit('invalid repository slug')
    baseline = dict(sourceUrl='https://github.com/'+repository, commit=commit, pcrs=report['pcrs'])
    out = ROOT/'out/review'
    out.mkdir()
    for name, record in [('comparison.json',report), ('unsigned-baseline.json',baseline)]:
        (out/name).write_text(json.dumps(record, sort_keys=True, indent=2)+'\n')
    for copy in ['a','b']:
        for name in ['describe.json','inputs.json','measurements.json','config.json']:
            shutil.copyfile(directory/copy/name, out/(copy+'-'+name))
    summary = ['## Matching StageX builds', '', 'Unsigned review record. No release or deployment.',
               '', '```', 'Commit '+commit, 'EIF SHA-256 '+report['sha256']]
    summary.extend(f'{key} {value}' for key, value in report['pcrs'].items())
    summary.append('```')
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as file:
        print('\n'.join(summary), file=file)
    # Check annotations are readable through the public Checks API even when
    # the reader cannot download the workflow's artifacts. Emit fixed keys only.
    values = {'commit': commit, 'eifSha256': report['sha256']}
    for key in ('PCR0', 'PCR1', 'PCR2'):
        value = report['pcrs'][key]
        if not re.fullmatch('[a-f0-9]{96}', value) or int(value, 16) == 0:
            raise SystemExit('invalid review measurement')
        values[key] = value
    print('::notice title=Unsigned StageX comparison::' +
          ' '.join(f'{k}={v}' for k, v in values.items()))
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == '__main__':
    main()
