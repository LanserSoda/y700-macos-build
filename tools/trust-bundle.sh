#!/bin/bash
# Bundle Apple's trust caches of the target macOS for the packing script.
#
# Usage: trust-bundle.sh PATH/TO/UniXNU OUTPUT
set -euo pipefail
cd "$1"
files=()
for component in StaticTrustCache Cryptex1,SystemTrustCache Cryptex1,AppTrustCache; do
  file=$(./unixnu ipsw fetch "$component" --os macos-27 | tail -1)
  [ -f "$file" ] || { echo "error: $component was not extracted: $file"; exit 1; }
  echo "$component: $file"
  files+=("$file")
done
python3 scripts/bundle-ipsw-trust.py "$2" "${files[@]}"
