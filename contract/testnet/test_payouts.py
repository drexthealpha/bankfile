"""Runs the Python example of ../client/README.md on testnet, exactly as printed. About a minute.

Usage, from the main folder: python -m pytest contract/testnet/test_payouts.py     (needs stellar-sdk 17 and pytest)
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_python_example_pays_once():
    example = re.search(r"```python\n(.*?)```", (ROOT / "contract/client/README.md").read_text(), re.S)[1]
    ran = subprocess.run(
        [sys.executable, "-c", example],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "contract/testnet")},
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert ran.returncode == 0, ran.stderr
    assert re.search(r"^paid [0-9a-f]{64}$", ran.stdout, re.M) and "again: AlreadyPaid" in ran.stdout
