# 20 public pain.001 files

Chosen by producer and version before our parser saw any of them. `files.json` has each web address, licence and sha256.
Repeat, from this folder, with the server's requirements installed:

    python3 fetch.py /tmp/files
    python3 run.py /tmp/files ../../server

`fetch.py` downloads the files we may not republish and stops with CHANGED if one is no longer the same. Files 16, 17, 18 and 20 are printed inside a page or a test, so it cuts them out; the sha256 is of the cut text. `truth.py` is a second reader that shares no code with the server.

## Kept in `kept/` (licence texts in `kept/licences/`)
| File | Made by | Licence |
|---|---|---|
| 08-taxilang-10.xml | Taxi | Apache-2.0 |
| 12-jaxb-tools-02.xml | jaxb-tools | BSD-2-Clause |
| 15-pain001-11.xml | pain001 | Apache-2.0 or MIT |
| 18-bank4j-03.xml | bank4j | MIT |
| 20-python-sepaxml-09.xml | python-sepaxml | MIT |

## Web address and hash only
- 01 to 05, 09: GPL, LGPL or AGPL. Allowed with conditions; we chose not to mix them in.
- 06, 07: in an MIT project, but named after a bank's own samples, so the real owner is unclear.
- 10: the file itself says copyright SKSF. 11: the file says it was edited at SIZ GmbH. The project's MIT licence may not cover them.
- 13, 14, 16, 17, 19: from the bank's or payment company's own site; no licence stated.

All names and accounts are examples made up by the producers, as far as we can see. We left out one test that names a real developer and one sample with a card-like number.
