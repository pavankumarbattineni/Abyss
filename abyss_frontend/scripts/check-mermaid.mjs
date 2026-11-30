/**
 * Guards the Mermaid clean-up (src/lib/mermaid-source.ts): the slips models
 * make that Mermaid rejects are repaired, and valid lines are left alone.
 * Runs before every build. Run on its own: node scripts/check-mermaid.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = await build({
  entryPoints: [join(root, "src/lib/mermaid-source.ts")],
  bundle: true,
  format: "esm",
  platform: "node",
  write: false,
  logLevel: "silent",
});
const { cleanMermaidSource } = await import(
  "data:text/javascript;base64," + Buffer.from(out.outputFiles[0].text).toString("base64")
);
const clean = (lines) => cleanMermaidSource(lines.join("\n")).split("\n");

// Sequence diagrams: ";" inside a message or note ends the statement in
// Mermaid (a real answer failed on "check key; write intent").
const seq = clean([
  "sequenceDiagram",
  "  participant DB as Strong payment store",
  "  P->>DB: Atomically check key; write intent, ledger/reservation, outbox",
  "  Note over P,DB: retry; same key",
  "  A->>B: hello;",
  "  A->>B: no semicolon here",
]);
assert.equal(seq[2], "  P->>DB: Atomically check key#59; write intent, ledger/reservation, outbox");
assert.equal(seq[3], "  Note over P,DB: retry#59; same key");
assert.equal(seq[4], "  A->>B: hello", "a ';' that only ends the line is dropped");
assert.equal(seq[5], "  A->>B: no semicolon here");

// Other diagrams keep their ';' handling (quoting), untouched by the above.
const flow = clean(["flowchart LR", "  A[Read; parse] --> B[Done]"]);
assert.equal(flow[1], '  A["Read; parse"] --> B[Done]');

// Existing repairs still apply.
assert.equal(clean(["flowchart LR", "  B[Embeddings (n x d)]"])[1], '  B["Embeddings (n x d)"]');
assert.equal(clean(["flowchart LR", "  classDef hot fill:#f00"])[1], "");

console.log("mermaid check: all cases pass");
