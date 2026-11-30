/**
 * Guards the Mermaid repair ladder (src/lib/mermaid-repair.ts): generic repairs
 * are tried in order, and lines the parser rejects are left out as a last
 * resort -- never the diagram type. A stand-in parser plays Mermaid here
 * (rejecting curly quotes, an unknown header and lines marked BAD); the real
 * parser is exercised against production diagrams outside the build.
 * Runs before every build. Run on its own: node scripts/check-mermaid-repair.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = await build({
  entryPoints: [join(root, "src/lib/mermaid-repair.ts")],
  bundle: true,
  format: "esm",
  platform: "node",
  write: false,
  logLevel: "silent",
});
const m = await import("data:text/javascript;base64," + Buffer.from(out.outputFiles[0].text).toString("base64"));

const KNOWN = ["graph", "flowchart", "sequenceDiagram", "sankey-beta", "xychart-beta", "pie", "timeline"];
async function parse(source) {
  const lines = source.split("\n");
  const header = lines.find((l) => l.trim() && !l.trim().startsWith("%%"))?.trim().split(/\s+/)[0];
  if (!KNOWN.includes(header)) throw new Error(`Parse error on line 1: unknown diagram ${header}`);
  lines.forEach((l, i) => {
    if (/[“”]/.test(l) || l.includes("BAD")) throw new Error(`Parse error on line ${i + 1}:\n...`);
  });
}

// Typography: curly quotes, long dashes in arrows, odd spaces.
assert.equal(m.plainTypography('A,“B”,1'), 'A,"B",1');
assert.equal(m.plainTypography("A —> B"), "A --> B");
assert.equal(m.plainTypography("A → B"), "A --> B");
assert.equal(m.plainTypography("a b​c"), "a bc");
// Headers: aliases and a missing direction; stray "mermaid"/fence lines go.
assert.equal(m.plainHeader("sankey\nA,B,1"), "sankey-beta\nA,B,1");
assert.equal(m.plainHeader("mermaid\ngraph\nA-->B"), "graph TD\nA-->B");
assert.equal(m.plainHeader("```mermaid\nflowchart LR\nA-->B\n```"), "flowchart LR\nA-->B");
// Labels: every flowchart label quoted; other diagram types untouched.
assert.equal(m.quoteAllLabels("graph TD\nA[Start] --> B{Ok?}"), 'graph TD\nA["Start"] --> B{"Ok?"}');
assert.equal(m.quoteAllLabels("pie\n\"A\": 1"), "pie\n\"A\": 1");

// A valid diagram is drawn as written.
assert.deepEqual(await m.drawableMermaid("graph TD\nA-->B", parse), { source: "graph TD\nA-->B", dropped: 0 });
// The production Sankey slip: curly quotes in one row, and "sankey" written without "-beta".
const sankey = 'sankey\nCoal,Thermal,1332\n"Large hydro",“Total generation”,148';
assert.deepEqual(await m.drawableMermaid(sankey, parse), { source: 'sankey-beta\nCoal,Thermal,1332\n"Large hydro","Total generation",148', dropped: 0 });
// Last resort: the lines the parser rejects are left out, the rest drawn.
const partly = await m.drawableMermaid("graph TD\nA-->B\nBAD line one\nB-->C\nBAD line two", parse);
assert.deepEqual(partly, { source: "graph TD\nA-->B\nB-->C", dropped: 2 });
// The diagram type is never dropped; nothing drawable gives null.
assert.equal(await m.drawableMermaid("notADiagram\nA-->B", parse), null);
assert.equal(await m.drawableMermaid("graph TD\n" + Array.from({ length: 9 }, () => "BAD").join("\n"), parse), null);

console.log("mermaid repair check: all cases pass");
