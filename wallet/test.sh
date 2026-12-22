#!/bin/sh
# Rebuilds the pages, compares them with built/, and runs every wallet test on Stellar testnet. About 7 minutes.
# Needs Node.js 22.12+, Python 3.11+ and Chrome or Chromium. The product itself needs none of these but Python.
# Optional: CHROME (browser path), PYTHON, WORK (folder for installs, default .work).
set -eu
cd "$(dirname "$0")"
mkdir -p "${WORK:=$PWD/.work}"
WORK=$(cd "$WORK" && pwd)
export PYTHONDONTWRITEBYTECODE=1 npm_config_cache="$WORK/npm-cache" PIP_NO_CACHE_DIR=1

chrome=${CHROME:-$(command -v google-chrome || command -v chromium || command -v chromium-browser || command -v chrome || true)}
[ -n "$chrome" ] || { echo "Chrome or Chromium not found. Set CHROME to its path."; exit 1; }

[ -d "$WORK/venv" ] || "${PYTHON:-python3}" -m venv "$WORK/venv"
"$WORK/venv/bin/pip" install -q -r ../server/requirements.txt playwright==1.63.0

sh rebuild.sh "$WORK/build"
"$WORK/venv/bin/python" -u test/run.py "$chrome" "$WORK"
