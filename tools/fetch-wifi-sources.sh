#!/bin/bash
# Get all locked sources of the Wi-Fi driver, with retries.
#
# tools/fetch-sources.py of UniXNU/Ath12kWifi tries each download once. One timeout then costs a whole build, and a
# cloud Mac can take hours to get. Its own checks (commits and SHA-256 of tools/source-lock.json) stay in force.
#
# Usage: fetch-wifi-sources.sh PATH/TO/Ath12kWifi
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
bash "$here/fetch-freebsd.sh" "$1"
cd "$1"
lock() { python3 -c 'import json, sys; print(json.load(open("tools/source-lock.json"))["supplicant"][sys.argv[1]])' "$1" | tr -d '\r'; }
archive=$(lock archive) want=$(lock sha256) url=$(lock url)
got() { [ -f "deps/$archive" ] && [ "$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "deps/$archive" | tr -d '\r')" = "$want" ]; }
for try in 1 2 3 4 5; do
  for from in "$url" "https://sources.buildroot.net/wpa_supplicant/$archive" \n              "https://ftp.osuosl.org/pub/blfs/conglomeration/wpa_supplicant/$archive"; do
    got && break 2
    rm -f "deps/$archive"
    curl -fsSL --connect-timeout 20 --max-time 120 -o "deps/$archive" "$from" || true
  done
  sleep 10
done
got || { rm -f "deps/$archive"; echo "could not download $archive"; exit 1; }
echo "$archive has the locked checksum"
for try in 1 2 3 4 5; do
  python3 tools/fetch-sources.py && exit 0
  # A clone that broke off halfway would be taken for a finished one.
  git -C deps/linux rev-parse -q --verify HEAD > /dev/null 2>&1 || rm -rf deps/linux
  sleep 20
done
exit 1
