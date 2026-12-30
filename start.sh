#!/bin/sh
# Runs the guided demo in your browser: ./start.sh
#   ./start.sh practice   the same demo without a network, for when the test network is down
#   ./start.sh check      checks everything that README.md says, about 10 minutes
#   ./start.sh test       the server's tests, without network
# It installs Python packages into server/.venv and nothing anywhere else.
# Normal use, with a sign-in for each person: server/README.md.
set -eu
cd "$(dirname "$0")"

stop() {
    printf '\nThis cannot start: %s\n%s\n' "$1" "$2" >&2
    exit 1
}

mode=${1:-demo}
case $mode in
    demo | practice | check | test | server) ;;
    *) stop "there is no '$mode' here." "Use ./start.sh, ./start.sh practice, ./start.sh check or ./start.sh test. For normal use see server/README.md." ;;
esac

BANKFILE_VENV=${BANKFILE_VENV:-$PWD/server/.venv}
export BANKFILE_VENV

if [ ! -f "$BANKFILE_VENV/ready" ]; then
    python=
    for name in python3 python3.14 python3.13 python3.12 python3.11; do
        if "$name" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            python=$name
            break
        fi
    done
    if [ -z "$python" ]; then
        found=$(python3 --version 2>/dev/null || echo "no Python")
        stop "it needs Python 3.11 or newer, and this computer has $found." \
            "Get it from https://www.python.org/downloads/ and run ./start.sh again."
    fi
    "$python" -c 'import ensurepip, venv' 2>/dev/null ||
        stop "$python is here, but its venv part is missing." \
            "On Debian or Ubuntu: sudo apt install python3-venv. Then run ./start.sh again."
    echo "First start: getting four Python packages, under a minute..."
    "$python" -m venv "$BANKFILE_VENV" ||
        stop "Python could not make the folder $BANKFILE_VENV." "Check the message above and the free disk space."
    "$BANKFILE_VENV/bin/pip" install --quiet --disable-pip-version-check -r server/requirements.txt ||
        stop "the Python packages could not be installed." \
            "Most often there is no internet, or a company network blocks https://pypi.org. The lines above say more."
    touch "$BANKFILE_VENV/ready"
fi

if [ "$mode" = test ] || [ "$mode" = check ]; then
    "$BANKFILE_VENV/bin/pip" install --quiet --disable-pip-version-check -r server/requirements-test.txt ||
        stop "the test tool could not be installed." "It needs internet once. The lines above say more."
    [ "$mode" = test ] || exec "$BANKFILE_VENV/bin/python" docs/check_all.py
    cd server
    exec "$BANKFILE_VENV/bin/python" -m pytest -q tests
fi

cd server
case $mode in
    server) shift ;;
    *) set -- "$mode" ;;
esac
exec "$BANKFILE_VENV/bin/python" -m bankfile "$@"
