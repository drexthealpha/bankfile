#!/bin/sh
# One command: makes a Python environment the first time, then starts the server.
# BANKFILE_LEDGER=practice ./start.sh   tries the screens without any ledger.
set -e
cd "$(dirname "$0")"
VENV="${BANKFILE_VENV:-.venv}"
if [ ! -f "$VENV/ready" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --disable-pip-version-check -r requirements.txt
  touch "$VENV/ready"
fi
exec "$VENV/bin/python" -m bankfile "$@"
