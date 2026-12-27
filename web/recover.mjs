// Makes ../pages/recover.html: one file that opens a supplier's wallet from its backup without any website, and
// ../pages/LICENSES.txt with the licence of every package that is inside the pages.
import { build } from "esbuild"
import { readFile, readdir, writeFile } from "node:fs/promises"

const out = process.env.OUT ?? "../pages", packages = new Set()
const bundle = async (entryPoints, more = {}) => {
  const made = await build({ entryPoints, bundle: true, format: "esm", minify: true, write: false, metafile: true, legalComments: "none", target: "es2022", define: { global: "globalThis" }, outdir: "x", ...more })
  for (const file of Object.keys(made.metafile.inputs)) {
    const found = file.match(/^(node_modules\/(?:.*\/node_modules\/)?(?:@[^/]+\/)?[^/]+)\//)
    if (found) packages.add(found[1])
  }
  return made.outputFiles[0].text
}
const script = (await bundle(["src/wallet/recover.js"])).replaceAll("</script", "<\\/script")
await writeFile(`${out}/recover.html`, (await readFile("src/wallet/recover.html", "utf8")).replace("/*recover.js*/", () => script))

await bundle(["src/main.tsx"], { alias: { "@": "./src" }, loader: { ".css": "empty" }, splitting: true }) // only to learn what is inside
let licences = "app.js, wallet.js and recover.html contain these packages, unchanged except for being joined and shortened.\n"
for (const folder of [...packages].sort()) {
  const { name, version, license } = JSON.parse(await readFile(`${folder}/package.json`, "utf8"))
  const file = (await readdir(folder)).find((f) => /^licen[cs]e/i.test(f))
  licences += `\n${"=".repeat(78)}\n${name} ${version}, ${license}\n\n${file ? (await readFile(`${folder}/${file}`, "utf8")).trim() : "(no licence file in the package)"}\n`
}
await writeFile(`${out}/LICENSES.txt`, licences)
