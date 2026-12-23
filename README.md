# Zero Indexer Shim for AWS Nitro Enclaves

[![Test and reproduce the Nitro EIF](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/workflows/verify.yml)

[简体中文](README.zh-CN.md) · [Build and deployment](docs/OPERATIONS.md) · [Verification results](docs/RESULTS.md) · [ZecBlock integration](docs/ZECBLOCK.md)

This repository adds native AWS Nitro attestation to the Shielded Labs Zero Indexer Shim used by Noir Wallet. A client can challenge the enclave, check the TLS certificate on its own connection, and compare the signed measurements with an independently rebuilt image. Verification requires Node.js and OpenSSL, with no AWS account, wallet or paid attestation service.

**NU8 candidate** · This checkout builds [upstream v0.3.0](https://github.com/ShieldedLabs/zero-indexer/tree/15206e145c70f9e8ac7a57cd6a470ef6a037779e). It parses V5, V6 and V7 transactions on NU8. With the configured Hub, the Shim rejects malformed transactions locally and sends transparent-only spends larger than the Hub frame to the backend. See the [upstream changes](https://github.com/ShieldedLabs/zero-indexer/blob/v0.3.0/CHANGELOG.md). To reproduce the deployed Noir v1.0.0 image based on upstream v0.2.0, check out the v1.0.0 tag.

**[v1.0.0](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/tag/v1.0.0)** publishes the [StageX PCR baseline](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.0.0/release.json) for [the tagged deployment source](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/c6c382ad2b7aa48bd8ea9b4979af2c1e0fc83fcb). Follow the [authentication and reproduction guide](https://github.com/NoirWallet/zero-indexer-shim-nitro/releases/download/v1.0.0/REPRODUCE.md) before using it. The [comparison](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/50648951813) verified two byte-identical builds. The [publication workflow](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/50655448943) attested the release metadata.

**Production deployment** · The operator deployed v1.0.0 to `tee.zknoir.com` on 2026-12-20. Checks at 18:03 and 18:12 UTC verified the Nitro evidence and TLS certificate binding. In each round, two fresh challenges and the pinned ZecBlock observer returned `published_match`. The [verification record](docs/RESULTS.md) covers those connections. Independent reproduction and listing by ZecBlock remain unconfirmed.

## Verify a deployment

Use Node.js 22.23.4 or Node.js 24 and OpenSSL 3 on your PATH. The verifier includes its JavaScript dependencies. Obtain an authenticated `release.json` for the exact deployment before running a release check.

```bash
./scripts/verify.sh --url https://tee.zknoir.com/attestation --baseline release.json --json
```

Each run requests fresh evidence from Noir's production endpoint. To check another deployment, use its lowercase DNS name, its authenticated baseline and the same HTTPS path on port 443.

| Output | What the verifier checks |
| --- | --- |
| `evidence` | COSE signature, X.509 chain to the pinned AWS Nitro root, nonce, timestamp and three nonzero SHA-384 measurements |
| `tlsBinding` | The signed domain and SHA-256 fingerprint of the leaf certificate match this HTTPS connection |
| `release` | PCR0, PCR1 and PCR2 match a single trusted local baseline |

Exit status 0 requires verified evidence, a matching TLS binding and a matching release. Omit `--baseline` for diagnostics. The release remains `unconfirmed` and the command exits nonzero. The client never learns trusted measurements from the server or follows manifest URLs.

## How a request is handled

The host forwards TCP 443 through gvproxy. The [measured launcher](build/launch.go) starts the network forwarder and runs the Shim with the configuration embedded in the EIF. The Shim retains rustls, TLS 1.3, in-enclave ACME issuance and renewal, and the dedicated TLS-ALPN-01 challenge branch.

1. Send a JSON object containing only `nonce` to `POST /attestation`. Encode 32 fresh random bytes in standard Base64. HTTP/2, HTTP/1.1 and TLS connections without ALPN are supported.
2. The [TLS patch](patches/noir.patch) fixes the selected certificate for the lifetime of the connection. The [native handler](shim/src/attestation.rs) passes the nonce and the domain and certificate fingerprint in signed user data to the AWS Nitro Security Module.
3. The response contains the unmodified COSE document in Base64. The client verifies the document against the [AWS Nitro root](https://docs.aws.amazon.com/enclaves/latest/user/verify-root.html) and checks the certificate from the same socket. A document may be at most five minutes old or 30 seconds ahead of the verifier's clock.

The endpoint runs before wallet routing and never forwards challenges to the Hub or backend. HTTP/1.1 serves only the attestation path. Wallet traffic keeps the upstream HTTP/2, gRPC-Web and transaction classification paths. The [reviewed route configuration](config/production.json) preserves the existing transaction Hub. Native attestation runs independently of the Hub and the legacy Caution relay.

## Run the tests

Start at the repository root. The first run fetches the pinned upstream sources, Rust crates and ZecBlock observer. Local tests use loopback connections, temporary certificates and simulated evidence. The default suite skips upstream opt-in tests that write fixtures or need a live chain.

```bash
rustup toolchain install 1.96.0 --profile minimal
./scripts/test-shim.sh
./scripts/zecblock.sh --offline-tests
python3 -B -m unittest discover -s tests -v
```

The Python suite requires Python 3.10+, Bash, Git, jq and SHA-256 utilities. Some checks need private operator receipts and skip in a fresh checkout. For real Nitro acceptance, follow the [operations guide](docs/OPERATIONS.md) on an authorized, isolated test host with a separate test domain.

## Automated verification

[GitHub Actions](docs/CI.md) runs tests, checks the unmodified upstream binary and compares two fresh StageX builds on separate runners. In a private repository these jobs only run on manual dispatch. A successful comparison produces an unsigned review artifact. No deployment or publication is performed.

## Rebuild an image

The default build uses Linux amd64, Docker BuildKit, the pinned StageX Rust toolchain, Go 1.26.2 and Nitro CLI 1.5.4. Have Bash, Git, tar, Python, jq and shasum available. Start with the lab configuration. It uses reserved addresses and a non-routable domain.

```bash
./scripts/build.sh config/lab.json out/lab
./scripts/reproduce.sh config/lab.json out/review
cat out/review/comparison.json
```

Each command requires a new output directory. The reproduction script builds two fresh source trees, checks both images with `nitro-cli describe-eif` and compares the measurements and file digests. The [source pins](scripts/sources.sh), [direct-Hub lockfile](build/Cargo.lock) and [EIF packer](build/eif.py) define the main inputs.

For an independent release audit, check out the authenticated deployment commit and run the same build profile with its tracked configuration. Verify the complete PCR set against the signed release record. Use the StageX profile for v1.0.0. The historical macOS cross-build has different measurements. A periodic observer check covers the connection it tested. It cannot attest to every wallet connection or to the Hub's software.

## Repository guide

- [Chinese operations manual](docs/OPERATIONS.md) covers configuration, builds, acceptance and rollback.
- [Single-host trial record](docs/SINGLE_HOST.md) documents an operator-specific maintenance session. Its machine-bound commands and receipts are excluded from Git.
- [File inventory](docs/FILES.md) maps the patch, source overlays, tests and operator tools.
- [Third-party notices](notices/) cover upstream components. The vendored [attestation JavaScript](verifier/vendor/tee-attestation-js/src/) retains its MIT notices.
