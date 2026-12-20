# Verification on GitHub Actions

[Workflow](../.github/workflows/verify.yml) · [Run history](https://github.com/NoirWallet/zero-indexer-shim-nitro/actions/workflows/verify.yml)

## When jobs run

| Repository and event | Tests | Upstream check and two StageX builds |
| --- | --- | --- |
| Private push or pull request | Skipped | Skipped |
| Manual run on `main` | Yes | Yes |
| Manual run on another branch | Yes | Skipped |
| Public pull request into `main` | Yes | Skipped |
| Public push to `main` | Yes | Yes |

Private pushes may show a skipped workflow in the Actions UI. The job conditions prevent runner allocation. Manual runs use the organization's Actions allowance and can incur charges. To run one later, choose **Actions → Test and reproduce the Nitro EIF → Run workflow**, select `main` and confirm. No cloud run is needed to clone or inspect this repository.

The workflow uses standard Ubuntu runners with read-only repository access and pinned action commits. It uses no deployment credentials, AWS account, enclave device or production requests. It never changes repository visibility, deploys a service, pushes a tag or publishes a release.

## Reading the results

1. The test job runs syntax checks, local Python fixtures, the pinned ZecBlock observer against loopback TLS, and the Rust suite against the patched Shim. Tests that depend on private operator receipts skip on clean checkouts.
2. The upstream check builds the unmodified Shielded Labs release with its original features and compares the binary against the pinned upstream digest. This job needs access to the upstream Git dependencies, including Nym.
3. Two other runners use separate clean checkouts and Docker builds without build caches. Each builds `config/production.json` without launching it. Nitro CLI reads the EIF in a container with networking disabled. Each job checks the embedded Shim and environment, then uploads `image-a-<commit>` or `image-b-<commit>` for three days.
4. After all three build jobs succeed, a fresh checkout reads the two artifacts as data. It checks the commit, profile, configuration and input hashes, parses EIF sections and recomputes PCR0/1/2. Both CLI records must agree with the files. The EIF files must also be byte-identical. Compare the PCRs in the job summary with an independently authenticated deployment record.

For a public run, the comparison check also emits an **Unsigned StageX comparison** notice with the full commit, EIF SHA-256 and PCR0/1/2. Reviewers can read these values without downloading executable files. Check the run conclusion and commit before comparing the values with an independent rebuild.

The final artifact, `unsigned-review-<commit>`, lasts seven days. It contains both sets of input, configuration, measurement and CLI records, the comparison and an **unsigned** baseline proposal. Treat these as review material. Neither a green workflow nor the baseline proposal establishes monitor approval. For release, follow the [release checks](OPERATIONS.md) from a reviewed, publicly accessible commit and authenticate the published baseline separately. A production release must use the measurements from the exact production build.

## Local checks

Run these from the repository root. See [README](../README.md) for toolchains. The pinned observer and upstream sources require network access on first use.

```bash
actionlint .github/workflows/verify.yml
python3 -B -m unittest discover -s tests -v
scripts/zecblock.sh --offline-tests
scripts/test-shim.sh
```

On a Linux amd64 machine with Docker and Nitro CLI 1.5.4, reproduce the full build locally with the following commands. The last command reads both local build records and checks them against the current commit. The output directory must be new, and the checkout must be clean.

```bash
scripts/check-upstream.sh
PROFILE=stagex scripts/reproduce.sh config/production.json out/local-review
python3 -B - <<'PY'
from pathlib import Path
from subprocess import check_output
from scripts.ci_compare import review
head = check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
print(review(Path('out/local-review'), Path.cwd(), head, 'stagex'))
PY
```

The macOS cross-compiler profile is also suitable for local testing. Use `PROFILE=mac-cross` and pass `'mac-cross'` to `review` when checking that profile. Its results do not establish a StageX baseline.
