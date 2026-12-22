#!/bin/sh
# Builds the pages and runs every test on this computer. One command, no accounts.
# Needs Node.js 22.12+, Python 3.11+, curl, unzip and Chrome or Chromium 125+.
# Uses Stellar testnet with throwaway keys. Takes about 5 minutes.
# Optional: CHROME (browser path), PYTHON, WORK (folder for installs, default .work).
set -eu
cd "$(dirname "$0")"
here=$PWD
mkdir -p "${WORK:=$here/.work}"
WORK=$(cd "$WORK" && pwd)
export PYTHONDONTWRITEBYTECODE=1 npm_config_cache="$WORK/npm-cache" PIP_NO_CACHE_DIR=1

chrome=${CHROME:-$(command -v google-chrome || command -v chromium || command -v chromium-browser || command -v chrome || true)}
[ -n "$chrome" ] || { echo "Chrome or Chromium not found. Set CHROME to its path."; exit 1; }
version=$("$chrome" --version | grep -oE '[0-9]+(\.[0-9]+){3}')

[ -d "$WORK/venv" ] || "${PYTHON:-python3}" -m venv "$WORK/venv"
"$WORK/venv/bin/pip" install -q -r requirements.txt

mkdir -p "$WORK/build"
cp -R package.json package-lock.json build.mjs page "$WORK/build/"
(cd "$WORK/build" && npm ci --silent --no-audit --no-fund && OUT="$WORK/dist" npm run --silent build)

# The test browser needs a driver of the same version.
driver=$WORK/chromedriver-$version
if [ ! -x "$driver" ]; then
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64) platform=linux64 ;;
        Darwin-arm64) platform=mac-arm64 ;;
        Darwin-x86_64) platform=mac-x64 ;;
        *) echo "No chromedriver download for this computer."; exit 1 ;;
    esac
    major=${version%%.*}
    list=https://googlechromelabs.github.io/chrome-for-testing/LATEST_RELEASE_$major
    base=https://storage.googleapis.com/chrome-for-testing-public
    curl -fsSo "$WORK/driver.zip" "$base/$version/$platform/chromedriver-$platform.zip" ||
        curl -fsSo "$WORK/driver.zip" "$base/$(curl -fsS "$list")/$platform/chromedriver-$platform.zip"
    unzip -qjo "$WORK/driver.zip" "*/chromedriver" -d "$WORK"
    mv "$WORK/chromedriver" "$driver"
fi

"$WORK/venv/bin/python" -m unittest discover -s test
rm -rf "$WORK/run"
mkdir "$WORK/run"
"$WORK/venv/bin/python" -u test/run.py "$driver" "$chrome" "$WORK/dist" ../contract/wasm/bankfile.wasm "$WORK/run"
