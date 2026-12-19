#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${PACKAGE:?}" "${VERSION:?}" "${RELEASE:?}" "${EL_VERSION:?}" "${ARCH:?}"
[[ $PACKAGE =~ ^[a-z0-9][a-z0-9-]*$ ]]
recipe=$(python3 -c 'import json,sys; print(json.load(open("packages/"+sys.argv[1]+"/package.json")).get("runtime_test_script",""))' "$PACKAGE")
if [[ -z "$recipe" ]]; then
    echo "No additional runtime test configured for $PACKAGE; recipe smoke tests apply."
    exit 0
fi
[[ $recipe == packages/"$PACKAGE"/* && -f $recipe ]]
bash "$recipe" "$(realpath "${OUTPUT_DIR:-out}")"
