#!/bin/bash
set -euo pipefail
unset NODE_TLS_REJECT_UNAUTHORIZED NODE_OPTIONS
exec node "$(dirname "$0")/../verifier/cli.mjs" "$@"
