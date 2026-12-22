// Builds the supplier's pages into built/, which the server serves. Only needed after a change in page/.
//   npm ci && npm run build        OUT=<folder> writes somewhere else
// recover.html becomes one file that works on its own. The same input gives the same bytes: rebuild.sh checks it.
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, readdir, writeFile } from "node:fs/promises";

const out = process.env.OUT ?? "built";
const packages = new Set();
const bundle = async (entry) => {
  const result = await build({
    entryPoints: [entry], bundle: true, format: "esm", minify: true, write: false, metafile: true, legalComments: "none",
    target: "es2022", define: { global: "globalThis" },
  });
  for (const file of Object.keys(result.metafile.inputs)) {
    const found = file.match(/^(node_modules\/(?:.*\/node_modules\/)?(?:@[^/]+\/)?[^/]+)\//);
    if (found) packages.add(found[1]);
  }
  return result.outputFiles[0].text;
};

await mkdir(out, { recursive: true });
await writeFile(`${out}/wallet.js`, await bundle("page/wallet.js"));
for (const name of ["index.html", "page.css", "app.js", "shared.js"]) await copyFile(`page/${name}`, `${out}/${name}`);
const script = (await bundle("page/recover.js")).replaceAll("</script", "<\\/script");
const html = await readFile("page/recover.html", "utf8");
await writeFile(`${out}/recover.html`, html.replace("/*recover.js*/", () => script));

// The licence of every package that is inside the bundles.
let licences = "wallet.js and recover.html contain these packages, unchanged except for being joined and shortened.\n";
for (const folder of [...packages].sort()) {
  const { name, version, license } = JSON.parse(await readFile(`${folder}/package.json`, "utf8"));
  const file = (await readdir(folder)).find((f) => /^licen[cs]e/i.test(f));
  licences += `\n${"=".repeat(78)}\n${name} ${version}, ${license}\n\n${file ? (await readFile(`${folder}/${file}`, "utf8")).trim() : "(no licence file in the package)"}\n`;
}
await writeFile(`${out}/LICENSES.txt`, licences);

const sums = [];
for (const name of (await readdir(out)).filter((n) => n !== "SHA256SUMS").sort()) {
  sums.push(`${createHash("sha256").update(await readFile(`${out}/${name}`)).digest("hex")}  ${name}\n`);
}
await writeFile(`${out}/SHA256SUMS`, sums.join(""));
