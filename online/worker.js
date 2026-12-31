// Runs BankFile's own server inside the browser: the same Python files, asked by the page instead of over a network.
// The contract, its payments and its refusals are on Stellar's test network, as with ./start.sh.
import { loadPyodide } from "./python/pyodide.mjs";

const say = (text, part) => postMessage({ say: text, part });

// All files are asked for at once: one after the other takes longer on a slow line.
const fetchAll = async () => {
  const { python, compiled, wheels } = await (await fetch("parts.json")).json();
  const names = [...python, ...compiled, "bankfile.zip", ...wheels, "in_browser.py"];
  let here = 0;
  const get = async (name) => {
    const answer = await fetch(name);
    if (!answer.ok) throw new Error(`${name} is missing.`);
    const content = await answer.arrayBuffer();
    say(`Loading the demo, ${++here} of ${names.length} files`, (0.8 * here) / names.length);
    return [name, content];
  };
  return { compiled, wheels, files: Object.fromEntries(await Promise.all(names.map(get))) };
};

const started = (async () => {
  const { compiled, wheels, files } = await fetchAll();
  say("Starting it", 0.8);
  const python = await loadPyodide({ indexURL: new URL("python/", self.location).href }); // its files are in the cache now
  await python.loadPackage(compiled.map((name) => new URL(name, self.location).href));
  for (const name of ["bankfile.zip", ...wheels]) python.unpackArchive(files[name], "zip", { extractDir: "/bankfile" });
  say("Asking Stellar's test network", 0.9);
  python.FS.writeFile("/bankfile/in_browser.py", new Uint8Array(files["in_browser.py"]));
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
