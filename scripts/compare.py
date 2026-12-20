#!/usr/bin/env python3
"""Compare two builds without assigning a monitor's reproduction status."""
import hashlib
import json
from pathlib import Path
import sys


def compare(first, second):
    if first.resolve() == second.resolve():
        raise ValueError('supply distinct output directories')
    results = []
    for out in [first, second]:
        measure = json.loads((out/'measurements.json').read_text())
        desc = json.loads((out/'describe.json').read_text())
        inputs = json.loads((out/'inputs.json').read_text())
        for f in ['candidate.eif', 'shim', 'gvproxy', 'shim.env']:
            if hashlib.sha256((out/f).read_bytes()).hexdigest() != measure['sha256'][f]:
                raise ValueError('artifact digest mismatch: ' + f)
        if not desc['CheckCRC'] or any(desc['Measurements'][k] != measure['pcrs'][k]
                                      for k in ('PCR0', 'PCR1', 'PCR2')):
            raise ValueError('describe-eif disagreement')
        results.append((measure, inputs))
    a, b = results
    if a[0]['pcrs'] != b[0]['pcrs']:
        raise ValueError('PCR mismatch')
    if a[0]['sha256']['candidate.eif'] != b[0]['sha256']['candidate.eif']:
        raise ValueError('same PCRs but different EIF bytes, inspect headers and metadata')
    if a != b:
        raise ValueError('build inputs or components differ')
    return {'pcrs':a[0]['pcrs'], 'sha256':a[0]['sha256']['candidate.eif'],
            'identicalBytes': True, 'deploymentCommit':a[1]['deploymentCommit']}


if __name__ == '__main__':
    print(json.dumps(compare(*map(Path, sys.argv[1:])), indent=2))
