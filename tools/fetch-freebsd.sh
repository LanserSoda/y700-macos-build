#!/bin/bash
# Get the locked FreeBSD sources of the Wi-Fi driver by commit.
#
# tools/fetch-sources.py of UniXNU/Ath12kWifi clones the tip of a branch and then wants the locked commit, which fails
# since that branch has moved on. It accepts a checkout that is already there, so make one at the locked commit.
#
# Usage: fetch-freebsd.sh PATH/TO/Ath12kWifi
set -euo pipefail
cd "$1"
read -r url commit < <(python3 -c 'import json; s = json.load(open("tools/source-lock.json"))["freebsd"]; print(s["url"], s["commit"])' | tr -d '\r')
mkdir -p deps
git init -q deps/freebsd
cd deps/freebsd
git remote add origin "$url"
for try in 1 2 3 4 5; do
  git fetch -q --depth 1 --filter=blob:none origin "$commit" && break
  [ "$try" = 5 ] && exit 1
  sleep 10
done
git sparse-checkout init --cone
for try in 1 2 3 4 5; do  # this downloads files too
  git checkout -q --detach "$commit" && break
  [ "$try" = 5 ] && exit 1
  sleep 10
done
[ "$(git rev-parse HEAD)" = "$commit" ]
echo "FreeBSD sources at $commit"
