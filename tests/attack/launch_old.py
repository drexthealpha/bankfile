"""Runs an old server file unedited and notes the PUBLIC addresses it makes. No secret is kept.

usage: launch_old.py SERVER.py ADDRESS_FILE DBFILE IBAN...
"""
import runpy
import sys

from stellar_sdk import Keypair

script, out = sys.argv[1:3]
make_key = Keypair.random


def noted():
    k = make_key()
    with open(out, "a") as f:
        f.write(k.public_key + "\n")
    return k


Keypair.random = noted
sys.argv = [script, *sys.argv[3:]]
runpy.run_path(script, run_name="__main__")
