import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const output = new URL("../../../frontend/vendor/modthumb/", import.meta.url);
await mkdir(output, { recursive: true });
await build({
  entryPoints: ["thumbnail-worker.mjs"],
  bundle: true,
  platform: "browser",
  format: "esm",
  minify: true,
  legalComments: "eof",
  outfile: fileURLToPath(new URL("worker.js", output)),
});
await cp(new URL("node_modules/texture2ddecoder-wasm/wasm/", import.meta.url), new URL("wasm/", output), { recursive: true });

const notices = [];
const licenses = {
  "unity-asset-reader": ["LICENSE", "NOTICE"],
  "unity-asset-reader-texture": ["LICENSE", "LICENSE-APACHE", "NOTICE"],
  "texture2ddecoder-wasm": ["LICENSE"],
  fflate: ["LICENSE"],
  lzma1: ["LICENSE"],
};
for (const [name, files] of Object.entries(licenses)) {
  for (const file of files) {
    notices.push(`${name} / ${file}\n${await readFile(new URL(`node_modules/${name}/${file}`, import.meta.url), "utf8")}`);
  }
}
await writeFile(new URL("LICENSES.txt", output), notices.join("\n\n"));
