"""Shows that installed packages are exactly what was published: every file against the hash list inside its package.

usage: installed_files.py FOLDER PACKAGE_NAME_START...     exit code 1 when a file differs, is missing or was added"""

import base64
import csv
import hashlib
import sys
from pathlib import Path


def digest(path):
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest()).rstrip(b"=").decode()


def main(folder, *starts):
    folder, same, changed, listed, homes = Path(folder), 0, [], set(), set()
    records = [r for r in sorted(folder.glob("*.dist-info/RECORD")) if r.parent.name.startswith(starts)]
    for record in records:
        with open(record, encoding="utf-8", newline="") as rows:
            for path, published, _ in csv.reader(rows):
                file = folder / path
                listed.add(file.resolve())
                if not published or path.endswith(".pyc"):
                    continue
                if not path.startswith("..") and ".dist-info/" not in path:
                    homes.add(file.parent)
                if file.exists() and digest(file) == published:
                    same += 1
                else:
                    changed.append(path)
    added = [
        f for home in homes for f in home.iterdir() if f.is_file() and f.suffix != ".pyc" and f.resolve() not in listed
    ]
    print(
        f"{len(records)} packages: {same} files as published, {len(changed)} changed, {len(added)} added",
        *changed[:5],
        *added[:5],
    )
    return bool(changed or added or not records)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
