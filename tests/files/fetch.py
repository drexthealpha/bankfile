"""Fetch the 20 public payment files listed in files.json, cut out the ones printed inside a page, check each sha256.
usage: python3 fetch.py OUTDIR        (add --freeze to write the hashes for the first time)"""
import hashlib, html, json, pathlib, re, sys, urllib.request

HERE = pathlib.Path(__file__).parent
FREEZE = "--freeze" in sys.argv


def cut(raw, rule):
    """whole: the file as served. The other rules copy text out of a page without changing it."""
    if rule == "whole":
        return raw
    kind, n = rule.split(":")
    text = raw.decode("utf-8")
    if kind == "pre":        # n-th <pre> block of an HTML page, tags removed, entities decoded
        blocks = [html.unescape(re.sub(r"<[^>]+>", "", b)) for b in re.findall(r"<pre[^>]*>(.*?)</pre>", text, re.S)]
    elif kind == "fence":    # n-th fenced block of a Markdown page
        blocks = re.findall(r"```\w*\n(.*?)```", text, re.S)
    elif kind == "document":  # n-th <Document>...</Document> in source code
        blocks = re.findall(r"<Document.*?</Document>", text, re.S)
    return blocks[int(n)].encode("utf-8")


def main():
    out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    path = HERE / "files.json"; files = json.loads(path.read_text()); bad = 0
    for f in files:
        kept = HERE / "kept" / f["name"]
        if kept.exists():
            data = kept.read_bytes()
        else:
            ask = urllib.request.Request(f["url"], headers={"User-Agent": "Mozilla/5.0"})
            data = cut(urllib.request.urlopen(ask, timeout=60).read(), f["cut"])
        digest = hashlib.sha256(data).hexdigest()
        if FREEZE:
            f["sha256"] = digest
        ok = digest == f["sha256"]; bad += not ok
        if ok:
            (out / f["name"]).write_bytes(data)
        print("ok     " if ok else "CHANGED", digest[:16], f["name"])
    if FREEZE:
        path.write_text(json.dumps(files, indent=1) + "\n")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
