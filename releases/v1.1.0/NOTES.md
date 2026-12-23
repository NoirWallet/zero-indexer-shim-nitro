# Noir Zero Indexer Shim for AWS Nitro Enclaves v1.1.0

This release updates the Shim to [Shielded Labs zero-indexer v0.3.0](https://github.com/ShieldedLabs/zero-indexer/tree/15206e145c70f9e8ac7a57cd6a470ef6a037779e) for NU8. It retains native AWS Nitro attestation, per-connection TLS certificate binding and in-enclave ACME certificate management.

## What changes for operators

- The Shim recognizes NU8 V5, V6 and V7 transaction formats. The Hub and backend settings match Noir v1.0.0.
- With a Hub configured, the Shim rejects unparseable submissions locally. Transparent-only spends larger than the Hub frame go to the backing indexer. Review the [upstream routing changes](https://github.com/ShieldedLabs/zero-indexer/blob/v0.3.0/CHANGELOG.md) before upgrading.
- PCR0 and PCR2 changed. PCR1 stayed the same. Always check all three measurements against one authenticated release.

## Build and verification

- [Deployment source 3d28e33](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/3d28e338b9babb861057f4e47e40efff0acf4e99)
- [Independent StageX runners and byte-for-byte comparison](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51339591511)
- EIF SHA-256 `03bd360b856380c1840808f760536b6c2aa62e7c5d41bd0ca9b9f547d8b25754`
- [Authentication and rebuild instructions](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/REPRODUCE.md) and [reference measurements](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.1.0/release.json)

The release assets contain metadata and a GitHub attestation bundle. The EIF can be rebuilt from source. The local V5, V6 and V7 routing tests used simulated peers. At publication, this build is awaiting live Nitro acceptance. Publishing these files leaves production unchanged. Use the baseline for the version actually deployed. ZecBlock reproduction and registry inclusion require separate review.
