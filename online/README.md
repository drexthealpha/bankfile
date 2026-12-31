# The demo without a server

One page that runs the whole guided demo in a browser: the same Python server, the same pages, and the real contract on Stellar's test network. Nothing to install and no sign-up for who opens it. [Open it](https://drexthealpha.github.io/bankfile/).

```
python3 online/build.py site               # about 23 MB, from pypi.org, npm and parts/
python3 -m http.server -d site 4320        # then open http://localhost:4320
```

Put the folder `site` on any host of plain files to share it. On GitHub: Actions, "Host on GitHub Pages", "Run workflow", and choose the demo. When the page is closed the demo company is gone.
