# ISO 20022 schemas

These are copies. The official source, https://www.iso20022.org, did not let us download, so **every file here comes from an unofficial public copy**.

| File | Taken from | Same definitions found in |
|---|---|---|
| pain.001.001.03, .09 | Go module `github.com/mgruener/iso20022tpl` | PyPI `pain001` 0.0.98, GitHub `raphaelm/python-sepaxml` |
| pain.001.001.04, .06 to .08, .10 | PyPI `pain001` 0.0.98 | the Go module above |
| pain.001.001.11 | PyPI `pain001` 0.0.98 | no second copy compared |
| camt.053.001.02 | the Go module | GitHub `genkgo/camt` |
| **pain.002.001.03** | the Go module | PyPI `pain001` 0.0.98. **No official copy seen, and we do not know whether the two copies are independent. Treat it as one unofficial source.** |

There is no copy of pain.001.001.05, which few programs write. Such a file is read, with a note that no schema was at hand.

"Same" means equal after removing comments and spaces and sorting the top-level definitions.
Compare them with the originals before real use.
