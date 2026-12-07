/**
 * Guards the gallery merge (src/lib/visuals/image-runs.ts): adjacent images
 * become one gallery without duplicates; anything else stays as written.
 * Runs before every build. Run on its own: node scripts/check-image-runs.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = await build({
  entryPoints: [join(root, "src/lib/visuals/image-runs.ts"), join(root, "src/lib/visuals/parse.ts")],
  bundle: true,
  format: "esm",
  platform: "node",
  write: false,
  outdir: "out",
  alias: { "@": join(root, "src") },
  logLevel: "silent",
});
const load = async (name) =>
  import("data:text/javascript;base64," + Buffer.from(out.outputFiles.find((f) => f.path.endsWith(name)).text).toString("base64"));
const { mergeImageRuns } = await load("image-runs.js");
const { parseVisual } = await load("parse.js");

const POSTER = "https://upload.wikimedia.org/wikipedia/en/b/bc/Interstellar_film_poster.jpg";
const STILL = "abyss-image:aGVsbG8.c2ln";
const SPACE = "https://upload.wikimedia.org/wikipedia/commons/a/aa/Black_hole.jpg";
const one = (src, extra = {}) => "```visual\n" + JSON.stringify({ format: "image", src, ...extra }) + "\n```";
const galleries = (text) => [...text.matchAll(/```visual\n(.*?)\n```/g)].map((m) => JSON.parse(m[1]));

// The Interstellar answer: a Markdown poster, then the poster again, a still and a picture as separate blocks.
const answer = `Images\n\n![Interstellar film poster](${POSTER})\n\n${one(POSTER, { source: "en.wikipedia.org" })}\n\n${one(STILL)}\n\n${one(SPACE)}\n\n## The story`;
const merged = mergeImageRuns(answer);
const [gallery] = galleries(merged);
assert.equal(galleries(merged).length, 1, "one gallery");
assert.deepEqual(gallery.images.map((i) => i.src), [POSTER, STILL, SPACE], "in order, the repeated poster once");
assert.ok(merged.startsWith("Images\n\n```visual") && merged.endsWith("\n\n## The story"), "the text around it is kept");
assert.ok(parseVisual(JSON.stringify(gallery)).ok, "the gallery is a valid image visual");

// Windows line endings (\r\n) merge the same way.
assert.deepEqual(galleries(mergeImageRuns(answer.replaceAll("\n", "\r\n")).replaceAll("\r\n", "\n"))[0].images.map((i) => i.src), [POSTER, STILL, SPACE]);

// Text between images keeps them apart; one image alone is left as written.
const apart = `${one(POSTER)}\n\nA paragraph.\n\n${one(SPACE)}`;
assert.equal(mergeImageRuns(apart), apart);
assert.equal(mergeImageRuns(`Intro\n\n${one(POSTER)}\n\nEnd`), `Intro\n\n${one(POSTER)}\n\nEnd`);
// An image the gallery wouldn't accept ends the run and stays as written.
const outside = `${one(POSTER)}\n\n![x](https://example.com/a.png)\n\n${one(SPACE)}`;
assert.equal(mergeImageRuns(outside), outside);
// An existing gallery joins a neighbouring image; at most 30 images (MAX_IMAGES).
const big = "```visual\n" + JSON.stringify({ format: "image", title: "Stills", images: Array.from({ length: 30 }, (_, i) => ({ src: `${SPACE}?${i}` })) }) + "\n```";
const capped = galleries(mergeImageRuns(`${big}\n${one(POSTER)}`))[0];
assert.equal(capped.images.length, 30);
assert.equal(capped.title, "Stills");
// Other visuals are never touched.
const chart = '```visual\n{"format":"chart","type":"bar","data":[]}\n```';
assert.equal(mergeImageRuns(`${chart}\n\n${chart}`), `${chart}\n\n${chart}`);

console.log("image runs check: all cases pass");
