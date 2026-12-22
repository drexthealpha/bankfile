// Bundles the two pages. recover.html becomes one file that works on its own.
import { build } from "esbuild";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";

const out = process.env.OUT ?? "dist";
const bundle = (entry) => build({
  entryPoints: [entry], bundle: true, format: "esm", minify: true, write: false, define: { global: "globalThis" },
}).then((result) => result.outputFiles[0].text);

await mkdir(out, { recursive: true });
await writeFile(`${out}/app.js`, await bundle("page/app.js"));
await copyFile("page/index.html", `${out}/index.html`);
const script = (await bundle("page/recover.js")).replaceAll("</script", "<\\/script");
const html = await readFile("page/recover.html", "utf8");
await writeFile(`${out}/recover.html`, html.replace("/*recover.js*/", () => script));
