// Runs the company's server inside this page. The pages ask it here instead of over a network (web/src/lib/server.ts).
"use strict";
(() => {
  // Each opening of the page makes a new server, which does not know a sign-in from before.
  try { sessionStorage.removeItem("bankfile-token"); } catch { /* nothing is remembered */ }
  // The first minute (minute.js) needs none of this. The server is fetched when somebody wants all twelve steps.
  let worker, from;
  const waiting = new Map();
  let number = 0;
  let ready;
  const started = new Promise((yes, no) => { ready = { yes, no }; });
  started.catch(() => {});

  // loading.html is on the screen until the first page is there.
  let doing = "Loading the demo", part = 0;
  const show = (text) => {
    const place = document.getElementById("loading");
    if (!place) return;
    place.querySelector("#full-loading [role=status]").textContent = text;
    place.querySelector("progress").value = part;
  };
  let timer;
  const look = () => {
    if (!document.querySelector("h1, #app [data-slot=card]")) return show(`${doing} (${Math.round((Date.now() - from) / 1000)} s). Nothing to install. Keep this page open: the company lives in it.`);
    clearInterval(timer);
    document.getElementById("loading")?.remove();
  };
  const end = (text) => { clearInterval(timer); show(text); };

  const heard = ({ data }) => {
    if (data.say) ({ say: doing, part } = data);
    else if (data.ready) { doing = "Opening a company for you on Stellar's test network"; part = 0.95; ready.yes(); }
    else if (data.failed) { const text = `This browser could not start it: ${data.failed}`; end(text); ready.no(new Error(text)); }
    else { waiting.get(data.id)(data); waiting.delete(data.id); }
  };
  const broken = (event) => { end(`This browser could not start it: ${event.message}`); ready.no(new Error(event.message)); };

  const begin = () => {
    if (worker) return;
    from = Date.now();
    timer = setInterval(look, 200);
    worker = Object.assign(new Worker("worker.js", { type: "module" }), { onmessage: heard, onerror: broken });
    document.getElementById("full-loading").hidden = false;
    document.getElementById("full").hidden = true;
  };
  addEventListener("DOMContentLoaded", () => {
    document.getElementById("full").onclick = begin;
    if (location.hash && !location.hash.startsWith("#pay=")) begin(); // a link to a page of the full demo
  });

  // The company lives in this page alone. Once it was made, the browser asks before a reload or a closed tab loses it.
  let made = false;
  addEventListener("beforeunload", (event) => { if (made) event.preventDefault(); });

  window.bankfileAsk = async (method, path, headers, body) => {
    made ||= path.endsWith("demo/do/open");
    await started;
    const sent = new Response(body); // turns a form into bytes, as fetch does
    if (body instanceof FormData) headers["Content-Type"] = sent.headers.get("Content-Type");
    const id = ++number, bytes = body ? new Uint8Array(await sent.arrayBuffer()) : null;
    const { status, type, content } = await new Promise((next) => {
      waiting.set(id, next);
      worker.postMessage({ id, method, path, headers, body: bytes });
    });
    return new Response(content, { status, headers: { "Content-Type": type } });
  };
})();
