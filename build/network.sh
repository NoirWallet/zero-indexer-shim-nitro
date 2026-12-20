#!/bin/bash
set -euo pipefail
src=$1
dest=$2
here=$(cd "$(dirname "$0")" && pwd)
test "$(go env GOVERSION)" = go1.26.2
export GOOS=linux GOARCH=amd64 GOAMD64=v1 CGO_ENABLED=0 GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOFLAGS='' GOENV=off
cd "$src"
for item in gvforwarder:./cmd/vm gvproxy:./cmd/gvproxy launch:"$here/launch.go"; do
    go build -mod=vendor -buildvcs=false -trimpath -ldflags="-s -w -buildid=" -o "$dest/${item%%:*}" "${item#*:}"
done
