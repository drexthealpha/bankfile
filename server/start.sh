#!/bin/sh
# Normal use, with a sign-in for each person. The guided demo is ../start.sh.
#   BANKFILE_LEDGER=practice ./start.sh   the same screens without any ledger
exec "$(dirname "$0")/../start.sh" server "$@"
