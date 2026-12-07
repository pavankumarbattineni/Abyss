/**
 * Guards how artifact code is laid out for reading (src/lib/format-code.ts):
 * crammed pages and components come back one statement per line, and
 * anything it can't format comes back exactly as written.
 * Runs before every build. Run on its own: node scripts/check-format-code.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const bundled = await build({
  entryPoints: [join(root, "src/lib/format-code.ts")],
  bundle: true,
  format: "esm",
  write: false,
  platform: "node",
  logLevel: "silent",
  // Prettier stays a real import, resolved from node_modules as the browser chunk is.
  external: ["prettier", "prettier/*"],
  absWorkingDir: root,
});
const tmp = join(root, "node_modules", ".cache", "check-format-code.mjs");
const { mkdir, writeFile, rm } = await import("node:fs/promises");
await mkdir(dirname(tmp), { recursive: true });
await writeFile(tmp, bundled.outputFiles[0].text);
const { formatCode } = await import("file://" + tmp.replace(/\\/g, "/"));

const lines = (text) => text.trim().split("\n").length;
const page =
  '<!DOCTYPE html><html><head><style>body{margin:0;font-family:sans-serif}.card{padding:16px;border-radius:8px}</style></head>' +
  '<body><div class="card"><h1>Hi</h1><button id="b">Go</button></div><script>const b=document.getElementById("b");' +
  'b.addEventListener("click",()=>{let n=0;n++;alert(n)})</script></body></html>';
const component =
  "export default function Counter(){const [n,setN]=React.useState(0);return <div className=\"p-4\"><p>{n}</p>" +
  "<button onClick={()=>setN(n+1)}>Add</button></div>}";

const cases = [
  ["a crammed page: one element per line, its CSS and script too", async () => {
    const out = await formatCode(page, "html");
    assert.ok(lines(out) >= 15, out);
    assert.match(out, /\n\s+\.card \{\n/);
    assert.match(out, /\n\s+let n = 0;\n/);
  }],
  ["a crammed component: one statement per line", async () => {
    const out = await formatCode(component, "react");
    assert.ok(lines(out) >= 8, out);
    assert.match(out, /const \[n, setN\] = React\.useState\(0\);/);
  }],
  ["formatting twice changes nothing more", async () => {
    const once = await formatCode(component, "react");
    assert.equal(await formatCode(once, "react"), once);
  }],
  ["code it can't parse comes back as written", async () => {
    const broken = "export default function X( { return <div>";
    assert.equal(await formatCode(broken, "react"), broken);
  }],
  ["a document is never reformatted", async () => {
    const doc = "# Title\n\n* one\n* two   \n";
    assert.equal(await formatCode(doc, "markdown"), doc);
  }],
];
try {
  for (const [name, check] of cases) {
    try {
      await check();
    } catch (error) {
      error.message = `${name}: ${error.message}`;
      throw error;
    }
  }
} finally {
  await rm(tmp, { force: true });
}
console.log(`format code check: all ${cases.length} cases pass`);
