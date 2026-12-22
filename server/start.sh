#!/bin/sh
# One command: makes a Python environment the first time, then starts the server.
#   ./start.sh demo                       guided demo: one person plays everyone, on Stellar testnet
#   ./start.sh                            normal use, with a sign-in for each person
#   ./start.sh practice                   the guided demo without a network
#   BANKFILE_LEDGER=practice ./start.sh   the same screens without any ledger
set -e
cd "$(dirname "$0")"
VENV="${BANKFILE_VENV:-.venv}"
if [ ! -f "$VENV/ready" ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "This needs Python 3.11 or newer (python3)."; exit 1; }
  echo "First start: getting five Python packages, under a minute..."
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --disable-pip-version-check -r requirements.txt
  touch "$VENV/ready"
fi
exec "$VENV/bin/python" -m bankfile "$@"
