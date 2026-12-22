#!/bin/sh
# Proof with a real accounting system, Tryton 8.2: bills paid and closed, a customer's invoice paid and closed.
# It downloads Tryton unedited from PyPI, where pip refuses any package whose hash is not the published one in tryton.txt.
# Then it runs both rounds on Stellar testnet with test money. About 10 minutes the first time, 5 after that.
# Needs Python 3.11 or newer and internet. Optional: WORK, a folder for the installs (default .work, 200 MB).
set -eu
cd "$(dirname "$0")"
here=$PWD
mkdir -p "${WORK:=$here/.work}/tryton"
work=$(cd "$WORK/tryton" && pwd)
export PYTHONDONTWRITEBYTECODE=1

if [ ! -f "$work/venv/ready" ]; then
    echo "Downloading Tryton from PyPI..."
    "${PYTHON:-python3}" -m venv "$work/venv"
    "$work/venv/bin/pip" install --quiet --disable-pip-version-check --require-hashes -r tryton.txt
    touch "$work/venv/ready"
fi
packages=$("$work/venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
unedited() { "$work/venv/bin/python" installed_files.py "$packages" trytond proteus; }

echo "Tryton before the test:"
unedited

round=$(mktemp -d "$work/round-XXXXXX")
mkdir "$round/db"
printf '[database]\nuri = sqlite://\npath = %s\n' "$round/db" > "$round/trytond.conf"
touch "$round/db/books.sqlite"
echo admin > "$round/password"      # only for this throwaway database
export TRYTONPASSFILE="$round/password"
echo "Making a new Tryton database (about two minutes)..."
admin() { "$work/venv/bin/trytond-admin" -c "$round/trytond.conf" -d books "$@" > "$round/install.log" 2>&1 || { tail -20 "$round/install.log"; exit 1; }; }
admin --all --email nobody@example.org
admin -u account_statement_sepa account_statement_rule account_payment_sepa account_invoice --activate-dependencies

"$work/venv/bin/python" tryton_books.py "$round"
echo "Tryton after the test:"
unedited
