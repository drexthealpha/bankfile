"""Fetches the 20 public payment files listed in files.json, cuts out those printed inside a page, and checks each sha256.

usage: python3 fetch.py OUTDIR        exit code 1 when a file is no longer the same"""

import hashlib
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent


def cut(raw, rule):
    """whole: the file as served. The other rules copy text out of a page without changing it."""
    if rule == "whole":
        return raw
    kind, number = rule.split(":")
    text = raw.decode("utf-8")
    if kind == "pre":  # n-th <pre> block of an HTML page, tags removed, entities decoded
        blocks = re.findall(r"<pre[^>]*>(.*?)</pre>", text, re.S)
        blocks = [html.unescape(re.sub(r"<[^>]+>", "", block)) for block in blocks]
    elif kind == "fence":  # n-th fenced block of a Markdown page
        blocks = re.findall(r"```\w*\n(.*?)```", text, re.S)
    elif kind == "document":  # n-th <Document>...</Document> in source code
        blocks = re.findall(r"<Document.*?</Document>", text, re.S)
    return blocks[int(number)].encode("utf-8")


def get(known):
    kept = HERE / "kept" / known["name"]
    if kept.exists():
        return kept.read_bytes()
    request = urllib.request.Request(known["url"], headers={"User-Agent": "bankfile-tests/1.0"})
    with urllib.request.urlopen(request, timeout=60) as answer:
        return cut(answer.read(), known["cut"])


def main(folder):
    out, changed = Path(folder), 0
    out.mkdir(parents=True, exist_ok=True)
    for known in json.loads((HERE / "files.json").read_text()):
        data = get(known)
        digest = hashlib.sha256(data).hexdigest()
        if digest == known["sha256"]:
            (out / known["name"]).write_bytes(data)
        else:
            changed += 1
        print("ok     " if digest == known["sha256"] else "CHANGED", digest[:16], known["name"])
    return bool(changed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else __doc__)
