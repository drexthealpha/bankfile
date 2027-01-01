# The demo without a server

The page opens with the first minute, `minute.js`. Type your own team and get a link: your client opens it on any device and pays everybody in one payment. Who gets how much is read from the contract, only the names and what you keep come from the link. Below it, type a bill, press once, and one payment pays you and five companies below you. Only you have a contract. It needs no server and no wallet.

A second button runs the whole guided demo in the browser: the same Python server, the same pages, and the real contract on Stellar's test network. Nothing to install and no sign-up for who opens it. [Open it](https://drexthealpha.github.io/bankfile/).

```
python3 online/build.py site               # about 23 MB, from pypi.org, npm and parts/
python3 -m http.server -d site 4320        # then open http://localhost:4320
```

Put the folder `site` on any host of plain files to share it. On GitHub: Actions, "Host on GitHub Pages", "Run workflow", and choose the demo. When the page is closed the demo company is gone.
