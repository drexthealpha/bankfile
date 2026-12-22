#!/bin/sh
# Builds the pages again from page/ and says whether they are, byte for byte, the ones in built/.
# usage: sh rebuild.sh [work folder]     Needs Node.js 22.12+ and internet.
set -eu
cd "$(dirname "$0")"
here=$PWD
work=${1:-$here/.work/build}
rm -rf "$work"
mkdir -p "$work"
cp -R package.json package-lock.json build.mjs page "$work/"
cd "$work"
npm ci --silent --no-audit --no-fund
OUT="$work/built" npm run --silent build
diff -r "$here/built" "$work/built" && echo "The rebuilt pages are the same as wallet/built."
