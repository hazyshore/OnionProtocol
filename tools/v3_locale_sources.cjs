const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");

// Use the parser shipped in the project's Node runtime without a download.
const parserPath = "internal/deps/acorn/acorn/dist/acorn";
const parser = new Module(parserPath);
const source = process.binding("natives")[parserPath];
if (!source) throw new Error("V3 localization generation needs Node with a bundled Acorn parser");
parser._compile(source, parserPath);

const directory = process.argv[2];
const strings = new Set();
const chinese = /[\u3400-\u9fff]/u;
function collect(value) {
  if (typeof value === "string" && chinese.test(value)) strings.add(value);
}
function visit(node) {
  if (!node || typeof node.type !== "string") return;
  if (node.type === "Literal") collect(node.value);
  if (node.type === "TemplateLiteral") {
    collect(node.quasis.map((part, index) => part.value.cooked + (index < node.expressions.length ? `{v${index}}` : "")).join(""));
  }
  for (const value of Object.values(node)) {
    if (Array.isArray(value)) value.forEach(visit);
    else if (value && typeof value === "object") visit(value);
  }
}
for (const name of fs.readdirSync(directory).filter(name => name.endsWith(".js"))) {
  const file = path.join(directory, name);
  const code = fs.readFileSync(file, "utf8");
  visit(parser.exports.parse(code, {ecmaVersion:"latest", sourceType:"module"}));
}
process.stdout.write(JSON.stringify([...strings]));
