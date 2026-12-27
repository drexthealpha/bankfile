// Runs the company's server inside this page. The pages ask it here instead of over a network (web/src/lib/server.ts).
"use strict";
(() => {
  const worker = new Worker("worker.js", { type: "module" });
  const waiting = new Map();
  let number = 0;
  let ready;
  const started = new Promise((yes, no) => { ready = { yes, no }; });
  started.catch(() => {});

  const now = document.createElement("p");
  now.setAttribute("role", "status");
  now.style.cssText = "margin:4rem 1rem;text-align:center;font:1rem system-ui";
  const from = Date.now();
  let doing = "Starting";
  const tick = () => { now.textContent = `${doing} (${Math.round((Date.now() - from) / 1000)} s)`; };
  const timer = setInterval(tick, 1000);
  addEventListener("DOMContentLoaded", () => { document.body.prepend(now); tick(); });
  const end = (text) => { clearInterval(timer); if (text) now.textContent = text; else now.remove(); };

  worker.onmessage = ({ data }) => {
    if (data.say) doing = data.say;
    else if (data.ready) { doing = "Making the company of the demo"; ready.yes(); }
    else if (data.failed) { const text = `This browser could not start it: ${data.failed}`; end(text); ready.no(new Error(text)); }
    else { end(""); waiting.get(data.id)(data); waiting.delete(data.id); }
  };
  worker.onerror = (event) => { end(`This browser could not start it: ${event.message}`); ready.no(new Error(event.message)); };

  window.bankfileAsk = async (method, path, headers, body) => {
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
