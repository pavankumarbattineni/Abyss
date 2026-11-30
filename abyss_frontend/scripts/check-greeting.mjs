/**
 * Guards the new-chat greeting (src/lib/greeting.ts): fits the time of day,
 * carries the name or reads well without one, and stays the same within an hour.
 * Runs before every build. Run on its own: node scripts/check-greeting.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = await build({
  entryPoints: [join(root, "src/lib/greeting.ts")],
  bundle: true,
  format: "esm",
  platform: "node",
  write: false,
  logLevel: "silent",
});
const { chatGreeting, greetingName } = await import(
  "data:text/javascript;base64," + Buffer.from(out.outputFiles[0].text).toString("base64")
);

// The Personalization name wins; else the display name's first word; else none.
assert.equal(greetingName("Pav", "Pavan Kumar"), "Pav");
assert.equal(greetingName("  ", "Pavan Kumar"), "Pavan");
assert.equal(greetingName(null, null), "");

const at = (day, hour) => new Date(2026, 10, 23 + day, hour, 30); // Mon 23 Nov 2026 + day
const wrong = { morning: /afternoon|evening|Still up|midnight/i, night: /morning|afternoon|Good evening/i };
for (let seed = 0; seed < 60; seed++) {
  const morning = chatGreeting("Pavan", at(2, 9), `agent-${seed}`); // a Wednesday
  assert.ok(morning.includes("Pavan") && !wrong.morning.test(morning), morning);
  const night = chatGreeting("Pavan", at(2, 23), `agent-${seed}`);
  assert.ok(!wrong.night.test(night), night);
  const anon = chatGreeting("", at(0, 15), `agent-${seed}`); // a Monday afternoon
  assert.ok(!anon.includes("{name}") && !anon.includes(", ?") && !/,\s*$/.test(anon), anon);
  // Weekday greetings only on their day.
  assert.ok(!/Monday|Friday|weekend|Sunday/i.test(chatGreeting("Pavan", at(2, 10), `x${seed}`)));
}
// Stable within the hour for one agent; varies across agents.
assert.equal(chatGreeting("Pavan", at(1, 10), "a"), chatGreeting("Pavan", new Date(2026, 10, 24, 10, 5), "a"));
assert.ok(new Set(Array.from({ length: 30 }, (_, i) => chatGreeting("Pavan", at(0, 10), `s${i}`))).size > 2);

console.log("greeting check: all cases pass");
