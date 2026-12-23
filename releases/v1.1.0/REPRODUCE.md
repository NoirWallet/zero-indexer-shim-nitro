# Noir Zero Indexer Shim for AWS Nitro Enclaves v1.1.0

This is the release of a deployment recipe and its reference measurements. The upstream Shielded Labs source is v0.3.0. Use the deployment commit and all three PCRs to identify this release. The upstream binary's version string alone cannot identify the deployment.

- Deployment tag [v1.1.0](https://github.com/NoirWallet/zero-indexer-shim-nitro/tree/v1.1.0) at `3d28e338b9babb861057f4e47e40efff0acf4e99`.
- [Build and comparison run](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/runs/51339591511) with two separate Linux amd64 runners.
- [Measured configuration](https://github.com/NoirWallet/zero-indexer-shim-nitro/blob/3d28e338b9babb861057f4e47e40efff0acf4e99/config/production.json) including TLS domain, Hub and backend.
- [Upstream v0.3.0](https://github.com/ShieldedLabs/zero-indexer/tree/15206e145c70f9e8ac7a57cd6a470ef6a037779e). The local NU8 routing checks used synthetic transactions and a loopback Hub. Production activation and hardware acceptance are separate steps.

## Authenticate the metadata

In an empty directory, use a recent GitHub CLI with permission to read this public repository. The release workflow authenticates the metadata using GitHub artifact attestations. The workflow runs on a separate publication branch. The measured software comes from the deployment tag above.

```bash
set -eu
repo=NoirWallet/zero-indexer-shim-nitro
gh release download v1.1.0 --repo "$repo"
for file in release.json SHA256SUMS; do
  gh attestation verify "$file" --repo "$repo" \
    --signer-workflow "$repo/.github/workflows/publish-v1.yml" \
    --source-ref refs/heads/release/v1.1.0 --deny-self-hosted-runners \
    --bundle provenance.json
done
sha256sum --check --strict SHA256SUMS
```

The bundle covers the five release metadata files. The EIF digest in EIF.SHA256 covers the unsigned image. Nitro hardware evidence must be obtained separately from an endpoint. The release distributes the source and measurements only.

## Rebuild

On a Linux x86_64 machine, install Git, Bash, tar, Docker with BuildKit, Go 1.26.2, Python 3.10+, jq, shasum, and Nitro CLI 1.5.4. If Nitro CLI is unavailable, use the repository's `scripts/get-cli.sh` with Docker and bsdtar to provision the pinned CLI for offline measurement. Building does not require an AWS account, enclave, wallet or TLS key. Fetching the pinned components requires Internet access.

Run from the same directory as the checked release files. Use a fresh checkout and keep the build outputs outside version control. No command below starts an enclave.

```bash
set -eu
git clone --branch v1.1.0 --single-branch https://github.com/NoirWallet/zero-indexer-shim-nitro.git source
cd source
commit=3d28e338b9babb861057f4e47e40efff0acf4e99
test "$(git rev-parse HEAD)" = "$commit"
test "$(jq -er .commit ../release.json)" = "$commit"
test -z "$(git status --porcelain)"
scripts/check-upstream.sh
PROFILE=stagex scripts/reproduce.sh config/production.json out/v1
for copy in a b; do
  python3 -B -m scripts.check_routes "out/v1/$copy"
  (cd "out/v1/$copy" && sha256sum --check --strict ../../../../EIF.SHA256)
done
jq -e --slurpfile ref ../release.json \
  '.identicalBytes and .deploymentCommit == $ref[0].commit and .pcrs == $ref[0].pcrs' \
  out/v1/comparison.json
```

Expect both files to match the published EIF digest and all three PCRs to match the same baseline. The CLI descriptions, component digests and build inputs are in each output folder. See `build-info.json` for the reference values. Use the StageX profile. The earlier macOS cross-build has different measurements.

## Check a live instance

Use Node.js 24 and OpenSSL 3. Run these checks from the source checkout only after an operator deploys this exact build. An endpoint still on a prior release will report a mismatch against this baseline.

```bash
scripts/verify.sh --url https://tee.zknoir.com/attestation --baseline ../release.json --json
scripts/zecblock.sh https://tee.zknoir.com/attestation ../release.json
```

A successful verification covers the observed connection and its fresh evidence. A successful rebuild alone cannot show which version a live server runs. Never replace the trusted measurements with values reported by the endpoint.
