// Gives the demo page its server: requests for this site go to the worker, all others to the network.
"use strict";
(() => {
  const worker = new Worker("worker.js", { type: "module" }), waiting = new Map(), network = window.fetch.bind(window);
  const now = document.getElementById("now"), began = Date.now();
  let doing = "Starting", number = 0;
  const tick = setInterval(() => { now.textContent = `${doing} (${Math.round((Date.now() - began) / 1000)} s)`; }, 250);

  const ask = (path, { method = "GET", headers = {}, body } = {}) => new Promise((done) => {
    waiting.set(++number, done);
    worker.postMessage({ id: number, method, path, headers: Object.fromEntries(new Headers(headers)), body });
  });
  window.fetch = async (address, options) => {
    if (typeof address !== "string" || !address.startsWith("/")) return network(address, options);
    const { status, type, content } = await ask(address, options);
    return new Response(content, { status, headers: { "Content-Type": type } });
  };
  // The supplier's fingerprint wallet needs a page of its own, so here the demo uses its test wallet, and says so.
  Object.defineProperty(window, "PublicKeyCredential", { value: undefined });

  const show = async () => {
    const page = new DOMParser().parseFromString(await (await window.fetch("/demo")).text(), "text/html");
    clearInterval(tick);
    page.querySelector("#screens")?.replaceChildren("For a new demo company, load this page again.");
    for (const part of page.querySelectorAll("link[href^='/static/'], script[src^='/static/']")) {
      const name = part.tagName === "LINK" ? "href" : "src";
      part.setAttribute(name, part.getAttribute(name).slice(1));
    }
    const scripts = [...page.querySelectorAll("script")];
    scripts.forEach((one) => one.remove());
    document.head.append(...page.querySelectorAll("head link"));
    Object.assign(document.body.dataset, page.body.dataset); // the form token is there
    document.body.replaceChildren(...page.body.childNodes);
    for (const { attributes, textContent } of scripts) {
      const script = document.createElement("script");
      for (const { name, value } of attributes) script.setAttribute(name, value);
      script.textContent = textContent;
      await new Promise((next) => { script.onload = script.onerror = next; document.body.append(script); if (!script.src) next(); });
    }
  };
  document.addEventListener("click", async (event) => {
    const link = event.target.closest?.("a[href^='/']");
    if (!link) return;
    event.preventDefault();
    const { type, content } = await ask(link.getAttribute("href"));
    const file = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([content], { type })) });
    if (type.includes("xml")) file.download = link.getAttribute("href").split("/").pop().replace(/(\.xml)?$/, ".xml");
    else file.target = "_blank";
    file.click();
  });
  worker.onmessage = ({ data }) => {
    if (data.say) doing = data.say;
    else if (data.ready) show();
    else if (data.failed) {
      clearInterval(tick);
      now.textContent = `This page could not start: ${data.failed}. Load it again, or run ./start.sh from the README.`;
    } else {
      waiting.get(data.id)(data);
      waiting.delete(data.id);
    }
  };
})();
