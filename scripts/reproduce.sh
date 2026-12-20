#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cfg=${1:-config/lab.json}
dir=${2:-out/reproduction}
test ! -e "$dir"
mkdir -p "$dir"
for name in a b; do "$here/build.sh" "$cfg" "$dir/$name"; done
python3 "$here/compare.py" "$dir/a" "$dir/b" >"$dir/comparison.json"
cat "$dir/comparison.json"
