#!/bin/sh
# Proof with a second real accounting system, Odoo Community 19.0 with the free bank file add-ons: bills paid and closed,
# a customer's invoice paid and closed.
# It downloads Odoo's source by its commit id, which is a hash of every file in it, and the add-ons from PyPI, where pip
# refuses any package whose hash is not the published one. Then it runs both rounds on Stellar testnet with test money.
# ./odoo.sh download stops after the download and the hashes. About 15 minutes the first time.
# Needs git, Python 3.12 or 3.13, internet, about 1.5 GB of disk and, for the round itself, the PostgreSQL server programs.
# Optional: WORK, a folder for the installs (default .work); PORT, for Odoo (default 8069).
set -eu
cd "$(dirname "$0")"
here=$PWD
mkdir -p "${WORK:=$here/.work}/odoo"
work=$(cd "$WORK/odoo" && pwd)
port=${PORT:-8069}
commit=f1d6952a9a0b127e8a76d0909f52a092e9900c6e     # branch 19.0 on 22 December 2026
addons=account_payment_batch_oca,account_payment_sepa_credit_transfer,account_statement_import_camt,account_reconcile_oca,l10n_nl
export PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1

stop() { echo "$1" >&2; exit 1; }
python=${PYTHON:-$(command -v python3.12 || command -v python3.13 || true)}
[ -n "$python" ] || stop "Odoo 19 needs Python 3.12 or 3.13. Set PYTHON to its path."

if [ ! -f "$work/ready" ]; then
    echo "Downloading Odoo's source, without translations and web pages it does not need here..."
    rm -rf "$work/source" "$work/addons" "$work/venv"
    git init -q "$work/source"
    cd "$work/source"
    git fetch -q --depth 1 --filter=blob:none https://github.com/odoo/odoo "$commit"
    git config remote.origin.url https://github.com/odoo/odoo       # where git gets the files that the checkout needs
    git config remote.origin.promisor true
    git config remote.origin.partialclonefilter blob:none
    git sparse-checkout set --no-cone '/odoo/' '/addons/' '/odoo-bin' '/requirements.txt' '/LICENSE' '!i18n/' '!i18n_extra/' \
        '!/addons/website*/static/' '!/addons/pos*/' '!/addons/l10n_*/' '/addons/l10n_nl/' '/addons/l10n_din5008*/' '!/addons/hr*/static/'
    git checkout -q --detach "$commit"
    cd "$here"
    echo "Downloading the add-ons and Python packages from PyPI..."
    "$python" -m venv "$work/venv"
    "$work/venv/bin/pip" install --quiet --no-deps --only-binary :all: --require-hashes --target "$work/addons" -r odoo_addons.txt
    "$work/venv/bin/pip" install --quiet --require-hashes -r odoo.txt
    "$python" -m venv "$work/ours"
    "$work/ours/bin/pip" install --quiet -r ../../server/requirements.txt
    touch "$work/ready"
fi

unedited() {
    [ "$(git -C "$work/source" rev-parse HEAD)" = "$commit" ] || stop "This is not the commit we asked for."
    changed=$(git -C "$work/source" status --porcelain | wc -l)
    echo "Odoo at commit $commit: $(git -C "$work/source" ls-files -t | grep -c '^H') files, $changed changed or added"
    [ "$changed" -eq 0 ] || exit 1
    printf 'Add-ons, '
    "$python" installed_files.py "$work/addons" odoo_addon
}

echo "Odoo before the test:"
unedited
[ "${1:-}" != download ] || exit 0

postgres=$(dirname "$(command -v initdb || ls /usr/lib/postgresql/*/bin/initdb 2>/dev/null | tail -1)")
[ -x "$postgres/initdb" ] || stop "The PostgreSQL server programs are missing. On Debian or Ubuntu: sudo apt install postgresql"
# PostgreSQL refuses to run as root, so there it runs as its own user.
if [ "$(id -u)" = 0 ]; then as_owner() { runuser -u postgres -- "$@"; }; else as_owner() { "$@"; }; fi
round=$(mktemp -d "$work/round-XXXXXX")
database=$(mktemp -d "${TMPDIR:-/tmp}/bankfile-db-XXXXXX")     # short, because a socket's path has room for 107 letters
[ "$(id -u)" != 0 ] || chown postgres "$database"
odoo=
finish() {
    [ -z "$odoo" ] || { kill "$odoo" 2>/dev/null; wait "$odoo" 2>/dev/null; } || true
    as_owner "$postgres/pg_ctl" -D "$database/data" -m immediate stop >/dev/null 2>&1 || true
    rm -rf "$database"
}
trap finish EXIT
trap 'exit 1' INT TERM

if "$python" -c "import socket; socket.create_connection(('127.0.0.1', $port), 2)" 2>/dev/null; then
    stop "Port $port is in use. Set PORT to a free one."
fi

echo "Making a new Odoo database (some minutes)..."
cd "$database"
as_owner "$postgres/initdb" -D "$database/data" -U odoo -A trust -E UTF8 --locale=C.UTF-8 >/dev/null
as_owner "$postgres/pg_ctl" -D "$database/data" -l "$database/log" -w -o "-k $database -c listen_addresses= -c fsync=off" start >/dev/null
"$postgres/createdb" -h "$database" -U odoo books
cd "$here"
cat > "$round/odoo.conf" <<CONF
[options]
db_host = $database
db_user = odoo
db_name = books
list_db = False
data_dir = $round/data
addons_path = $work/source/addons,$work/addons/odoo/addons
http_interface = 127.0.0.1
http_port = $port
workers = 0
max_cron_threads = 0
CONF
"$work/venv/bin/python" "$work/source/odoo-bin" -c "$round/odoo.conf" -i "$addons" --without-demo=True --stop-after-init > "$round/install.log" 2>&1 || { tail -20 "$round/install.log"; exit 1; }
"$work/venv/bin/python" "$work/source/odoo-bin" -c "$round/odoo.conf" > "$round/odoo.log" 2>&1 &
odoo=$!
tries=0
until "$python" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$port/web/login', timeout=5)" 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 90 ] && kill -0 "$odoo" 2>/dev/null || { tail -20 "$round/odoo.log"; stop "Odoo did not start."; }
    sleep 1
done

"$work/ours/bin/python" odoo_books.py "$round" "http://127.0.0.1:$port"
echo "Odoo after the test:"
unedited
