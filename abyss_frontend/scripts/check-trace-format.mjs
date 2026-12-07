/**
 * Guards how Tracing and Token Usage write numbers (src/lib/trace-format.ts):
 * tokens and cost as LangSmith shows them, so the two can be compared at a glance.
 * Runs before every build. Run on its own: node scripts/check-trace-format.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const bundled = await build({
  entryPoints: [join(root, "src/lib/trace-format.ts")],
  bundle: true,
  format: "esm",
  write: false,
  platform: "node",
  logLevel: "silent",
  // Icons are irrelevant here: a stub stands in for lucide-react.
  plugins: [{
    name: "stub-icons",
    setup(b) {
      b.onResolve({ filter: /^lucide-react$/ }, () => ({ path: "icons", namespace: "stub" }));
      b.onLoad({ filter: /.*/, namespace: "stub" }, () => ({
        contents: "export const Bot = 0, Brain = 0, Database = 0, FileText = 0, Link2 = 0, Search = 0, Wrench = 0;",
      }));
    },
  }],
});
const { formatCost, formatTokens, formatTokensExact, previewLine } = await import(
  `data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString("base64")}`
);

// Tokens: LangSmith's figures for the same traces.
for (const [value, shown] of [
  [0, "0"], [608, "608"], [38_902, "38.9K"], [450_006, "450K"], [266_836, "266.8K"],
  [1_178_839, "1.179M"], [1_935_000, "1.935M"], [999_960, "1M"], [12_345_678, "12.35M"],
]) {
  assert.equal(formatTokens(value), shown, `formatTokens(${value})`);
}
assert.equal(formatTokensExact(1_149_354), "1,149,354");

// Cost: LangSmith's figures for the same traces.
for (const [value, shown] of [
  [null, "—"], [0.00004, "<$0.0001"], [0.003986, "$0.004"], [0.016086, "$0.0161"],
  [0.046953, "$0.047"], [0.0111, "$0.0111"], [0.08, "$0.08"], [12.345, "$12.35"],
]) {
  assert.equal(formatCost(value), shown, `formatCost(${value})`);
}
// One readable line for a table cell.
assert.equal(previewLine('{ "title": "Curated Beautiful Destinations" }'), "Curated Beautiful Destinations");
assert.equal(
  previewLine("Pavan, here's a **one-stop** list:\n\n```visual\n{\"format\":\"image\"}\n```\nMore"),
  "Pavan, here's a one-stop list: More",
);
assert.equal(previewLine("```visual\n{\"format\":\"image\",\"images\":[{\"src\":\"https://x"), "Visual");
assert.equal(previewLine("## Places\n- [Taj Mahal](https://x) at dawn"), "Places Taj Mahal at dawn");
assert.equal(previewLine("   "), null);
assert.equal(previewLine("Used *web_search* twice"), "Used web_search twice");
console.log("trace-format: all cases pass");
