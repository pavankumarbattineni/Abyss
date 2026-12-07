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
  // Both modules: number formats (trace-format) and message handling (trace-messages).
  stdin: {
    contents: 'export * from "./src/lib/trace-format.ts"; export * from "./src/lib/trace-messages.ts";',
    resolveDir: root,
    loader: "ts",
  },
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
const { formatCost, formatTokens, formatTokensExact, previewLine, topModels, turnOutput, toMessages } = await import(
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
// Token usage by model: the top five, the rest as "Others", nothing lost.
const tally = (model, total) => ({
  model, provider: "x", input_tokens: total - 10, uncached_input_tokens: total - 30, cache_read_tokens: 15, cache_write_tokens: 5,
  output_tokens: 10, reasoning_tokens: 2, total_tokens: total, cost_usd: total / 1e6, calls: 1,
});
const seven = [100, 700, 300, 500, 200, 600, 400].map((t, i) => tally(`m${i}`, t));
const rows = topModels(seven);
assert.deepEqual(rows.map((r) => r.model), ["m1", "m5", "m3", "m6", "m2", "Others"]);
assert.deepEqual(rows[5].others, ["m4", "m0"]);
assert.equal(rows[5].total_tokens, 300);
assert.equal(rows[5].calls, 2);
for (const key of ["total_tokens", "input_tokens", "output_tokens", "cache_read_tokens", "calls"]) {
  assert.equal(rows.reduce((s, r) => s + r[key], 0), seven.reduce((s, r) => s + r[key], 0), `topModels keeps every ${key}`);
}
assert.equal(topModels(seven.slice(0, 5)).length, 5);
assert.equal(topModels(seven.slice(0, 5)).some((r) => r.others), false);
// A turn's output: only its own messages (the agent returns the whole conversation).
const q1 = { type: "human", id: "q1", content: "first" }, a1 = { type: "ai", id: "a1", content: "one" };
const q2 = { type: "human", id: "q2", content: "second" }, a2 = { type: "ai", id: "a2", content: "two" };
assert.deepEqual(turnOutput({ messages: [q2] }, { messages: [q1, a1, q2, a2] }), { value: { messages: [q2, a2] }, leftOut: 2 });
assert.deepEqual(turnOutput({ messages: [{ content: "x" }] }, { messages: [q1, a1, q2, a2] }).value, { messages: [q2, a2] });
assert.deepEqual(turnOutput({ messages: [q1] }, { messages: [q1, a1] }), { value: { messages: [q1, a1] }, leftOut: 0 });
assert.deepEqual(turnOutput({ a: 1 }, "text"), { value: "text", leftOut: 0 });
// Messages in every shape runs carry them: plain, serialised, normalised.
const serialised = { lc: 1, type: "constructor", id: ["langchain", "schema", "messages", "AIMessage"], kwargs: { content: [{ type: "text", text: "Hi" }], tool_calls: [{ name: "search", args: { q: "x" } }] } };
assert.deepEqual(toMessages([[{ lc: 1, id: ["x", "SystemMessage"], kwargs: { content: "be brief" } }, serialised]]), [
  { role: "system", content: "be brief", name: undefined, tool_calls: undefined },
  { role: "assistant", content: "Hi", name: undefined, tool_calls: [{ name: "search", args: { q: "x" } }] },
]);
assert.equal(toMessages({ messages: [{ role: "user", content: "q" }] })[0].role, "user");
assert.equal(toMessages({ messages: [{ type: "human", content: "q" }], other: 1 }), null); // other fields: shown as fields
assert.equal(toMessages([{ foo: 1 }]), null);
assert.equal(toMessages({ input: "x" }), null);
// A serialised turn: scoped by the question's id.
const lcq = (id, text) => ({ lc: 1, id: ["x", "HumanMessage"], kwargs: { id, content: text } });
assert.equal(turnOutput({ messages: [lcq("b", "two")] }, { messages: [lcq("a", "one"), serialised, lcq("b", "two"), serialised] }).leftOut, 2);
console.log("trace-format: all cases pass");
