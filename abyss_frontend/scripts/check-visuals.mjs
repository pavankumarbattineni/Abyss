/**
 * Guards the native visual formats (src/lib/visuals, src/components/visuals):
 * a realistic spec for every format -- written the loose way models write
 * them (numbers as strings, ranges as objects, formulas with implicit
 * multiplication) -- must validate, render on the server without throwing,
 * draw no NaN/Infinity coordinates, and copy as text. The interactive
 * (abyss-ui) charts (area, scatter, histogram, box plot) must validate too.
 * Runs before every build. Run on its own: node scripts/check-visuals.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { SAMPLES } from "./visual-samples.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const RENDERERS = {
  plot: "PlotVisual",
  geometry: "GeometryVisual",
  "vector-field": "VectorFieldVisual",
  "number-line": "NumberLineVisual",
  venn: "VennVisual",
  molecule: "MoleculeVisual",
  "periodic-table": "PeriodicTableVisual",
  "energy-levels": "EnergyLevelsVisual",
  circuit: "CircuitVisual",
  steps: "StepsVisual",
  spreadsheet: "SpreadsheetVisual",
  image: "ImageVisual",
};
const entry = [
  'export { parseVisual } from "@/lib/visuals/parse";',
  'export { visualToText } from "@/lib/visuals/registry";',
  'export { VISUAL_SCHEMAS } from "@/lib/visuals/schemas";',
  'export { splitInlineFenceJson } from "@/lib/visuals/fences";',
  'export { parseInteractiveBlock, interactiveBlockToText, histogramBins, quartiles } from "@/lib/interactive";',
  'export { renderToStaticMarkup } from "react-dom/server";',
  'export { createElement } from "react";',
  ...Object.entries(RENDERERS).map(([file, name]) => `export { ${name} } from "@/components/visuals/${file}";`),
].join("\n");

const cacheDir = join(root, "node_modules", ".cache");
mkdirSync(cacheDir, { recursive: true });
const outfile = join(cacheDir, "check-visuals.mjs");
await build({
  stdin: { contents: entry, resolveDir: root, loader: "ts" },
  absWorkingDir: root,
  bundle: true,
  format: "esm",
  platform: "node",
  packages: "external",
  jsx: "automatic",
  outfile,
  logLevel: "silent",
});
const m = await import(pathToFileURL(outfile).href);


const BAD_COORDINATE = /="[^"]*(NaN|Infinity)[^"]*"/;
for (const [key, spec] of Object.entries(SAMPLES)) {
  const parsed = m.parseVisual(JSON.stringify(spec));
  assert.ok(parsed.ok, `${key}: ${parsed.ok ? "" : parsed.errors.join("; ")}`);
  const Renderer = m[RENDERERS[parsed.format]];
  let html;
  try {
    html = m.renderToStaticMarkup(m.createElement(Renderer, { data: parsed.data }));
  } catch (err) {
    assert.fail(`${key}: render threw ${err.stack}`);
  }
  assert.ok(html.length > 50, `${key}: rendered almost nothing`);
  const bad = BAD_COORDINATE.exec(html);
  assert.ok(!bad, `${key}: bad coordinate ${bad?.[0].slice(0, 120)}`);
  assert.ok(m.visualToText(parsed.data).trim().length > 0, `${key}: empty copy-as-text`);
}
assert.deepEqual(Object.keys(RENDERERS).filter((f) => !(f in SAMPLES)), [], "a format has no sample");

// Unsafe or broken specs are rejected with a readable reason.
const rejects = [
  [{ format: "image", src: "https://evil.example.com/a.png" }, "src"],
  [{ format: "image", src: "http://upload.wikimedia.org/a.png" }, "src"],
  [{ format: "image", images: [{ src: "https://upload.wikimedia.org/a.png" }, { src: "https://evil.example.com/b.png" }] }, "images"],
  [{ format: "venn", sets: [{ id: "a", label: "A" }] }, "sets"],
];
for (const [spec, field] of rejects) {
  const parsed = m.parseVisual(JSON.stringify(spec));
  assert.ok(!parsed.ok && parsed.errors.some((e) => e.startsWith(field)), `should reject ${JSON.stringify(spec)}: ${JSON.stringify(parsed)}`);
}

// Not drawable as written: adapted to a format that fits, with nothing lost.
const ev = [{ date: "1969", title: "ARPANET" }, { date: "1991", title: "WWW" }];
// The list under another name ("items" for a timeline's "events").
const renamed = m.parseVisual(JSON.stringify({ format: "timeline", items: ev }));
assert.ok(renamed.ok && renamed.format === "timeline" && renamed.data.events.length === 2, JSON.stringify(renamed));
// A format that doesn't exist: the one the data fits.
const unknown = m.parseVisual(JSON.stringify({ format: "chronology", events: ev }));
assert.ok(unknown.ok && unknown.format === "timeline" && unknown.adaptedFrom === "chronology", JSON.stringify(unknown));
// One broken entry among good ones is left out, the rest drawn.
const oneBad = m.parseVisual(JSON.stringify({ format: "timeline", events: [...ev, { date: "2004", title: "Web 2.0" }, "stray"] }));
assert.ok(oneBad.ok && oneBad.data.events.length === 3, JSON.stringify(oneBad));
// JSON slips beyond quotes and commas (unquoted keys, a missing comma) are repaired.
const slips = m.parseVisual('{format: "timeline", events: [{date: "1969", title: "ARPANET"} {date: "1991", title: "WWW"}]}');
assert.ok(slips.ok && slips.data.events.length === 2, JSON.stringify(slips));
// What fits nowhere keeps its data for the fallback view; plain text is never an error card.
const nowhere = m.parseVisual(JSON.stringify({ format: "map", places: [{ name: "Paris", lat: 48.8, lon: 2.3 }] }));
assert.ok(!nowhere.ok && nowhere.value?.places?.length === 1, JSON.stringify(nowhere));

// JSON written on the fence line is moved onto its own line.
assert.equal(m.splitInlineFenceJson('x\n```visual {"format":"plot"}```\ny'), 'x\n```visual\n{"format":"plot"}\n```\ny');
assert.equal(m.splitInlineFenceJson('```visual {"a":1}\n```'), '```visual\n{"a":1}\n```');
assert.equal(m.splitInlineFenceJson('```python x = {}\n```'), '```python x = {}\n```');

// search_images results pasted bare (no "format") still draw as images; unsafe hosts still fail.
const bare = m.parseVisual(JSON.stringify([{ src: "https://upload.wikimedia.org/a.png", author: "A", license: "CC0" }, { src: "https://thumb.wikimedia.org/b.png" }]));
assert.ok(bare.ok && bare.format === "image" && bare.data.images.length === 2, JSON.stringify(bare));
assert.ok(!m.parseVisual(JSON.stringify({ src: "https://evil.example.com/a.png" })).ok);
// A signed web image (through the server's proxy) is accepted, with its site credited.
const web = m.parseVisual(JSON.stringify({ format: "image", src: "abyss-image:aHR0cHM6Ly9pbWcuZXhhbXBsZS5jb20vaHAuanBn.c2lnbmF0dXJl", source: "example.com" }));
assert.ok(web.ok && web.data.images[0].source === "example.com", JSON.stringify(web));
assert.ok(!m.parseVisual(JSON.stringify({ format: "image", src: "abyss-image:not a token" })).ok);
// The list under another name, or after a {"format":"image"} header, too.
const items = m.parseVisual(JSON.stringify({ format: "image", items: [{ src: "https://upload.wikimedia.org/a.png" }] }));
assert.ok(items.ok && items.data.images.length === 1, JSON.stringify(items));
const headed = m.parseVisual('{"format":"image"}\n' + JSON.stringify([{ src: "https://upload.wikimedia.org/a.png" }]));
assert.ok(headed.ok && headed.data.images.length === 1, JSON.stringify(headed));

// Valid JSON is never "repaired": curly quotes and ", ]" inside strings stay text
// (a real job sheet broke on: listing says “Actively hiring.”).
const quoted = m.parseVisual(JSON.stringify({ format: "spreadsheet", sheets: [{ name: "Jobs", columns: ["Note"], rows: [["listing says “Actively hiring.”"], ["a, ]"]] }] }));
assert.ok(quoted.ok && quoted.data.sheets[0].rows[0][0] === "listing says “Actively hiring.”" && quoted.data.sheets[0].rows[1][0] === "a, ]", JSON.stringify(quoted));
// ...while curly quotes used as JSON quotes, and trailing commas, are still forgiven.
const curly = m.parseVisual('{“format”: “venn”, “sets”: [{“id”: “a”, “label”: “A”}, {“id”: “b”, “label”: “B”},]}');
assert.ok(curly.ok, JSON.stringify(curly));

// Lenient: a misspelt molecule key still draws; an entry with no structure is dropped.
const typo = m.parseVisual(JSON.stringify({ format: "molecule", molecules: [{ smiles: "O" }, { smils: "C", name: "Methane" }, { name: "nothing" }] }));
assert.ok(typo.ok && typo.data.molecules.length === 2 && typo.data.molecules[1].smiles === "C", JSON.stringify(typo));

// Lenient: a reversed or broken range is dropped (auto range), not fatal.
const lenient = m.parseVisual(JSON.stringify({ format: "plot", x: [5, 1], y: [0, "2pi"], functions: [{ y: "x" }] }));
assert.ok(lenient.ok && lenient.data.x === undefined && Math.abs(lenient.data.y[1] - 2 * Math.PI) < 1e-9, JSON.stringify(lenient));

// Interactive (abyss-ui) charts.
const block = m.parseInteractiveBlock(
  JSON.stringify({
    version: 1,
    components: [
      { type: "area_chart", x: ["Q1", "Q2", "Q3"], series: [{ name: "Users", data: [1, 3, 2] }] },
      { type: "scatter_chart", series: [{ name: "Trials", points: [[1, 2], { x: 2, y: 4.1 }, [3, 6.2]] }], trend: true, xLabel: "dose" },
      { type: "histogram", values: [1, 2, 2, 3, 3, 3, 4, 9], bins: "4" },
      { type: "box_plot", groups: [{ name: "A", values: [1, 2, 3, 4, 10] }, { name: "B", values: [2, 3, 3, 5] }] },
    ],
  }),
);
assert.ok(block && block.skipped === 0, `abyss-ui: ${JSON.stringify(block)}`);
assert.equal(block.components.length, 4);
// Tables as models also write them: columns as {key, label}, rows as objects.
const objTable = m.parseInteractiveBlock(JSON.stringify({ version: 1, components: [{ type: "table",
  columns: [{ key: "p", label: "Property" }, { key: "s", label: "Series" }], rows: [{ p: "R", s: "12 Ω" }] }] }));
assert.deepEqual([objTable.components[0].columns, objTable.components[0].rows], [["Property", "Series"], [["R", "12 Ω"]]]);
assert.ok(m.interactiveBlockToText(block).includes("Trials"));
assert.deepEqual(m.histogramBins([0, 1, 2, 3], 2).map((b) => b.count), [2, 2]);
assert.deepEqual(m.quartiles([1, 2, 3, 4, 5]), { min: 1, q1: 2, median: 3, q3: 4, max: 5 });

console.log(`visuals: ${Object.keys(SAMPLES).length} specs rendered, ${rejects.length} rejected, 4 charts parsed`);
