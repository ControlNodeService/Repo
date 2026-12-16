#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${PACKAGE:?}" "${VERSION:?}" "${RELEASE:?}" "${EL_VERSION:?}" "${ARCH:?}"
[[ $PACKAGE =~ ^[a-z0-9][a-z0-9-]*$ && $VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $RELEASE =~ ^[1-9][0-9]*$ ]]
[[ $EL_VERSION == 9 || $EL_VERSION == 10 ]]
[[ $ARCH == x86_64 || $ARCH == aarch64 ]]
[[ $(uname -m) == "$ARCH" ]]
recipe=$(python3 -c 'import json,sys; print(json.load(open("packages/"+sys.argv[1]+"/package.json"))["build_script"])' "$PACKAGE")
[[ $recipe == packages/"$PACKAGE"/* && -f $recipe ]]
output=$(realpath -m "${OUTPUT_DIR:-out}")
mkdir -p "$output"
docker run --rm --env PACKAGE --env VERSION --env RELEASE --env EL_VERSION --env ARCH \
  -v "$PWD:/repo:ro" -v "$output:/output" \
  "almalinux:$EL_VERSION" bash "/repo/$recipe"
