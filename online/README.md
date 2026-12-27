# The demo without a server

One page that runs the whole guided demo in a browser: the same Python server, the same pages, and the real contract on Stellar's test network. Nothing to install and no sign-up for who opens it.

```
python3 online/build.py site               # about 17 MB, from pypi.org, npm and Pyodide, each file checked
python3 -m http.server -d site 4320        # then open http://localhost:4320
```

Put the folder `site` on any host of plain files to share it. The first start takes about half a minute. When the page is closed the demo company is gone.
