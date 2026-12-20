# Noir Zero Indexer Shim for AWS Nitro Enclaves v1.0.0

This first release publishes the source recipe and reference measurements for the Noir deployment of the Zcash Zero Indexer Shim.

- Native Nitro remote attestation with fresh, 32-byte challenges and a binding to the TLS certificate selected for each connection.
- In-enclave rustls and ACME, with HTTP/2 and HTTP/1.1 attestation support.
- A standalone verifier and reproducible x86_64 StageX builds. No paid attestation service is required.

**Deployment status.** The operator tested this candidate on Nitro and restored the previous version afterward. Publishing these measurements does not activate a service or imply ZecBlock listing.

## Reference build

- [Deployment source c6c382a](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/c6c382ad2b7aa48bd8ea9b4979af2c1e0fc83fcb)
- [Two clean builds and byte-for-byte comparison](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/50648951813)
- EIF SHA-256 `44dbd651f1bba059a4d15c0ca39e381b0a126a86ae98a2d461bae354dee7c573`

## Verify

Download [REPRODUCE.md](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.0.0/REPRODUCE.md) for authentication, build and verification commands. The [PCR baseline](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.0.0/release.json) is bound to the tagged commit. Authenticate it using the GitHub attestation bundle and check SHA256SUMS before use.

The source archives are provided by GitHub. The attached metadata describes the image you can rebuild from those sources. No EIF or private operational data is included.
