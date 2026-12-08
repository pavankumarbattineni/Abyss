/**
 * Guards how an answer is laid out (src/lib/reasoning.ts answerParts): the
 * chat shows a turn in the order it happened -- each step (thinking, a tool,
 * a specialist) between the text written before and after it, using the
 * position (`at`) every step records. Runs before every build; a change that
 * reorders or merges steps fails the build instead of confusing the chat.
 * Run on its own: node scripts/check-answer-parts.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const bundled = await build({
  entryPoints: [join(root, "src/lib/reasoning.ts")],
  bundle: true,
  format: "esm",
  write: false,
  platform: "node",
  logLevel: "silent",
});
const { answerParts, visibleSteps, backgroundActivity, groupStepsByAgent, formatElapsed, workTime, artifactCard } = await import("data:text/javascript;base64," + Buffer.from(bundled.outputFiles[0].text).toString("base64"));

const step = (id, at) => ({ kind: "tool_call", id, agent: "agent", toolName: "search", status: "succeeded", at });
const shape = (parts) =>
  parts.map((p) => (p.kind === "text" ? `T(${p.text.trim()})` : `S[${p.items.map((i) => i.id).join(",")}]`)).join(" ");
const twoParts = "Part one.\n\nPart two.";

const cases = [
  ["an old message (no positions): steps, then the text, as before", "Answer.", [step("a"), step("b")], "S[a,b] T(Answer.)"],
  ["research first, then one answer", "Answer.", [step("a", 0), step("b", 0)], "S[a,b] T(Answer.)"],
  ["an answer between steps keeps their order", twoParts, [step("a", 0), step("b", 9)], "S[a] T(Part one.) S[b] T(Part two.)"],
  ["only a blank line between steps doesn't split them", "Hi.\n\nMore.", [step("a", 3), step("b", 5)], "T(Hi.) S[a,b] T(More.)"],
  ["a position past the text (taken back by a rewind) stays last", "Short.", [step("a", 0), step("b", 40)], "S[a] T(Short.) S[b]"],
  ["live: a step started before any text", "", [step("a", 0)], "S[a]"],
  ["a step without a position stays with the one before it", twoParts, [step("a", 0), step("b", 9), step("c")], "S[a] T(Part one.) S[b,c] T(Part two.)"],
  // A cut-off reply's continuation once saved its thought mid-block: the block must stay whole.
  ["a step inside a code block waits until the block closes", "Hi.\n```visual\n{\n}\n```\nAfter.", [step("a", 0), step("b", 14)], "S[a] T(Hi.\n```visual\n{\n}\n```) S[b] T(After.)"],
  ["a step inside a block left open goes after it", "```js\nx", [step("a", 7)], "T(```js\nx) S[a]"],
];
for (const [name, content, steps, expected] of cases) {
  assert.equal(shape(answerParts(content, steps)), expected, name);
}

// Background steps run but are never listed; while one runs, the chat only says
// what it's doing. A tool declares that itself (backend tool_display.py): its
// calls carry `background`, the status -- the chat knows no tool names.
const call = (id, toolName, status, at, background) => ({ kind: "tool_call", id, agent: "agent", toolName, status, at, background });
const turn = [
  step("a", 0),
  call("f", "any_format_tool", "succeeded", 0, "Preparing visuals…"),
  call("i", "any_image_tool", "succeeded", 9, "Finding images…"),
  call("p", "a_future_tool", "succeeded", 9, "Doing something…"),
];
const background = [
  ["background steps neither show nor split the text", () =>
    assert.equal(shape(answerParts(twoParts, visibleSteps(turn))), "S[a] T(Part one.\n\nPart two.)")],
  ["nothing running: no status", () => assert.equal(backgroundActivity(turn), null)],
  ["a running background step says its own status", () =>
    assert.equal(backgroundActivity([...turn, call("j", "any_image_tool", "running", 9, "Finding images…")]), "Finding images…")],
  ["a tool without the mark stays a listed step", () => {
    assert.equal(visibleSteps([call("x", "search_images", "running", 0)]).length, 1);
    assert.equal(backgroundActivity([call("x", "search_images", "running", 0)]), null);
  }],
];
for (const [name, check] of background) {
  try {
    check();
  } catch (error) {
    error.message = `${name}: ${error.message}`;
    throw error;
  }
}
// Each specialist's steps are listed under its own "Asked" row (display only).
const ask = (id, target) => ({ kind: "delegation", id, agent: "agent", target, task: "t" });
const by = (id, agent) => ({ kind: "tool_call", id, agent, toolName: "web_search", status: "succeeded" });
const ids = (items) => groupStepsByAgent(items).map((i) => i.id).join(",");
const grouping = [
  ["parallel specialists' calls go under their own Asked rows", () =>
    // Recorded interleaved, as parallel specialists run.
    assert.equal(ids([ask("A", "x"), ask("B", "y"), by("x1", "x"), by("y1", "y"), by("x2", "x"), by("y2", "y")]), "A,x1,x2,B,y1,y2")],
  ["the main agent's steps stay in time order around them", () =>
    assert.equal(ids([by("m1", "agent"), ask("A", "x"), by("x1", "x"), by("m2", "agent")]), "m1,A,x1,m2")],
  ["a specialist asked twice keeps each batch under its own request", () =>
    assert.equal(ids([ask("A", "x"), by("x1", "x"), ask("A2", "x"), by("x2", "x")]), "A,x1,A2,x2")],
  ["nothing is added, dropped or changed", () => {
    const items = [ask("A", "x"), ask("B", "y"), by("y1", "y"), by("x1", "x"), by("m1", "agent")];
    const out = groupStepsByAgent(items);
    assert.equal(out.length, items.length);
    assert.ok(items.every((i) => out.includes(i)));
  }],
];
for (const [name, check] of grouping) {
  try {
    check();
  } catch (error) {
    error.message = `${name}: ${error.message}`;
    throw error;
  }
}
// Elapsed times: one format for the total thinking time and each step.
const elapsed = [[45_000, "45s"], [60_000, "60s"], [65_000, "1m 5s"], [125_000, "2m 5s"], [180_000, "3m"], [400, "<1s"], [0, null], [undefined, null]];
for (const [ms, want] of elapsed) assert.equal(formatElapsed(ms), want, `formatElapsed(${ms})`);
const thoughts = [
  { kind: "thought", durationMs: 40_000 },
  { kind: "tool_call", durationMs: 9_000 },
  { kind: "thought", durationMs: 25_000 },
];
assert.equal(formatElapsed(workTime(thoughts)), "1m 14s"); // thoughts and tool calls together
assert.equal(workTime([{ kind: "delegation", durationMs: 5_000 }]), undefined);

// Artifacts: a saved write is its own card part, after all the answer's text; a running
// write is a "writing" card; a read or a rejected write stays an ordinary step.
const saved = { artifact_id: "a1", title: "Pricing", type: "html", version: 2, note: "Blue header" };
const write = { kind: "tool_call", id: "w", agent: "agent", toolName: "edit_artifact", status: "succeeded", artifact: true, at: 6, output: JSON.stringify(saved) };
const read = { kind: "tool_call", id: "r", agent: "agent", toolName: "read_artifact", status: "succeeded", artifact: true, at: 6, output: '"Pricing" (html), version 1 of 1' };
assert.deepEqual(artifactCard(write), { status: "saved", ref: saved });
assert.equal(artifactCard(read), null);
assert.equal(artifactCard({ ...write, output: "Error: Edit 1: the text to replace wasn't found." }), null);
assert.deepEqual(artifactCard({ ...write, status: "running", output: undefined, input: '{"title":"Pricing","content_chars":1200}' }), { status: "writing", title: "Pricing", chars: 1200 });
assert.deepEqual(
  answerParts("Intro.Done.", [read, write]).map((part) => part.kind),
  ["text", "activity", "text", "artifact"],
);
// A card written between two steps doesn't split them: one group, then the text, then the card.
const think = { kind: "thought", id: "t1", agent: "agent", content: "Planning", at: 0 };
const think2 = { kind: "thought", id: "t2", agent: "agent", content: "Checking", at: 0 };
const laid = answerParts("All done.", [think, { ...write, at: 0 }, think2]);
assert.deepEqual(laid.map((part) => part.kind), ["activity", "text", "artifact"]);
assert.deepEqual(laid[0].items.map((item) => item.id), ["t1", "t2"]);

// The same artifact changed twice in one answer: a card for each version, in order.
const v3 = { ...write, id: "w3", at: 6, output: JSON.stringify({ ...saved, version: 3 }) };
const both = answerParts("Intro.Done.", [write, v3]).filter((part) => part.kind === "artifact");
assert.deepEqual(both.map((part) => artifactCard(part.item).ref.version), [2, 3]);

// One version saved twice in an answer (written, then fixed): one card, the last save.
const fixed = { ...write, id: "w4", at: 6 };
const once = answerParts("Intro.Done.", [write, fixed]).filter((part) => part.kind === "artifact");
assert.deepEqual(once.map((part) => part.item.id), ["w4"]);

console.log(`answer layout check: all ${cases.length + background.length + grouping.length} cases pass`);
