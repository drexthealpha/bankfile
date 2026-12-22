"""How many lines does the server hold only because of their free text?

usage: python false_holds.py FOLDER_OF_PAIN001_FILES
Every different text in those files, and in the two samples here, goes to one linked supplier with its own amount and
its own file. Nothing is approved. For each text it prints the state, the reason, and what a person sees in it.
"""
import html
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

from adapter_new import New, PORT
from files import BOLT, HERE, Line, make

# Judged by reading the texts: one of them names several invoices, and a text without any digit names none, so holding
# it is right (rule 3). The rest name one number.
SEVERAL = re.compile(r"RECHNUNG 1111 .*1112")


def texts(folder):
    seen = {}
    for f in sorted(pathlib.Path(folder).glob("*.xml")) + sorted((HERE / "samples").glob("*.xml")):
        for tx in ET.parse(f).iter():
            if tx.tag.endswith("}CdtTrfTxInf") or tx.tag == "CdtTrfTxInf":
                found = [" ".join((e.text or "").split()) for e in tx.iter() if e.tag.endswith("Ustrd")]
                if any(found) and any(c.isalnum() for c in "".join(found)):
                    seen.setdefault(" ".join(found), f.name)
    return seen


if __name__ == "__main__":
    t = New("practice", PORT)
    t.start()
    try:
        false = single = 0
        for i, (text, name) in enumerate(texts(sys.argv[1]).items()):
            page = t.page(t.file_of(t.send_file(make([Line(BOLT, f"{20 + i}.50", text)])).text))
            state = re.search(r'<span class="state">(.*?)</span></td>\s*<td>(.*?)(?:<form|<em|</td>)', page, re.S)
            several = bool(SEVERAL.search(text)) or not re.search("[0-9]", text)
            wrong = state[1] == "Held" and not several
            single, false = single + (not several), false + wrong
            print(f"{'FALSE HOLD' if wrong else state[1]:11}{name:36}{text[:60]!r}  {html.unescape(state[2]).strip()[:110]}")
        print(f"held without need: {false} of {single} texts that name exactly one number")
    finally:
        t.stop()
