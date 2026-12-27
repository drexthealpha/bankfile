// Runs BankFile's own server inside the browser: the same Python files, asked by the page instead of over a network.
// The contract, its payments and its refusals are on Stellar's test network, as with ./start.sh.
import { loadPyodide } from "./python/pyodide.mjs";

const started = (async () => {
  const say = (text) => postMessage({ say: text });
  say("Loading Python into this page");
  const python = await loadPyodide({ indexURL: new URL("python/", self.location).href });
  say("Loading BankFile");
  const { compiled, wheels } = await (await fetch("parts.json")).json();
  await python.loadPackage(compiled.map((name) => new URL(name, self.location).href));
  for (const name of ["bankfile.zip", ...wheels]) {
    python.unpackArchive(await (await fetch(name)).arrayBuffer(), "zip", { extractDir: "/bankfile" });
  }
  say("Asking Stellar's test network");
  python.FS.writeFile("/bankfile/in_browser.py", await (await fetch("in_browser.py")).text());
  python.runPython("import sys; sys.path.insert(0, '/bankfile')");
  return python.pyimport("in_browser");
})();

// One question at a time, in the order in which they came. What the server does in the background comes after each answer.
let last = started.then(
  () => postMessage({ ready: true }),
  (error) => postMessage({ failed: error.message }),
);
onmessage = ({ data: { id, method, path, headers, body } }) => {
  last = last.then(async () => {
    const app = await started;
    try {
      const [status, type, content] = app.answer(method, path, JSON.stringify(headers), body ?? new Uint8Array()).toJs();
      postMessage({ id, status, type, content });
    } catch (error) {
      postMessage({ id, status: 500, type: "application/json", content: new TextEncoder().encode(JSON.stringify({ error: String(error.message) })) });
    }
    app.after();
  });
};
