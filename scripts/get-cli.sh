#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .work/cli .work/awsbin
rpm=aws-nitro-enclaves-cli-1.5.4-0.amzn2023.x86_64.rpm
if [[ ! -f .work/cli/$rpm ]]; then
    docker run --rm --platform linux/amd64 --tmpfs /var/cache/dnf:rw,size=768m -v "$PWD/.work/cli:/out" \
      amazonlinux@sha256:420626b3a88df1e5f87b9edb925aabe5ba35d1637b7ada340221f84895b61586 \
      sh -ec 'dnf -q --setopt=install_weak_deps=0 install --downloadonly --downloaddir=/out -y aws-nitro-enclaves-cli-1.5.4-0.amzn2023; rpmkeys --checksig /out/aws-nitro-enclaves-cli-[0-9]*'
fi
echo "ba4fef588515331410fe46680b671cf9b89680ccb377ed595a7d28e22a33baaf  .work/cli/$rpm" | shasum -a 256 -c -
bsdtar -xf ".work/cli/$rpm" -C .work/awsbin ./usr/bin/nitro-cli
