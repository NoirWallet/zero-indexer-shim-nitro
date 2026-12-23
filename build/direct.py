"""Remove only optional Nym dependencies in a disposable direct-Hub build.
The untouched feature-capable manifest and full lock are available via prepare ... full.
"""
from pathlib import Path
import sys

manifest = Path(sys.argv[1])
text = manifest.read_text().split('# Substitute the vendored slim copy')[0]
for name in ('nym-sdk', 'nym-topology', 'ed25519-zebra-4', 'mixnet-driver', 'mixnet-localnet'):
    prefix = name + ' = '
    if sum(line.startswith(prefix) for line in text.splitlines()) != 1:
        raise ValueError(name)
    text = '\n'.join(line for line in text.splitlines() if not line.startswith(prefix)) + '\n'
# Keep v0.3.0's Kani lint configuration and declare the disabled feature names.
marker = "check-cfg = ['cfg(kani)']"
if text.count(marker) != 1:
    raise ValueError('unexpected upstream lint configuration')
text = text.replace(marker, '''check-cfg = ['cfg(kani)', 'cfg(feature, values("mixnet-driver", "mixnet-localnet"))']''')
manifest.write_text(text)
