/**
 * Guards how an image block lays out its pictures (src/lib/visuals/image-layout.ts):
 * by count, the model's hint only where it fits, and the viewer's sharper copy.
 * Runs before every build. Run on its own: node scripts/check-image-layouts.mjs
 */
import { build } from "esbuild";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const bundled = await build({
  entryPoints: [join(root, "src/lib/visuals/image-layout.ts")],
  bundle: true,
  format: "esm",
  write: false,
  platform: "node",
  logLevel: "silent",
});
const { completeThumb, imageLayout, largerImage, GALLERY_FROM } = await import(
  "data:text/javascript;base64," + Buffer.from(bundled.outputFiles[0].text).toString("base64")
);

const thumb = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Taj_Mahal.jpg/800px-Taj_Mahal.jpg";
const cases = [
  ["one picture: shown whole", () => assert.equal(imageLayout(1), "single")],
  ["two: side by side", () => assert.equal(imageLayout(2), "pair")],
  ["three: one row, no scrolling", () => assert.equal(imageLayout(3), "trio")],
  ["four to eight: a scrolling row", () => [4, 6, 8].forEach((n) => assert.equal(imageLayout(n), "row"))],
  ["nine or more: a gallery without being asked", () => assert.equal(imageLayout(GALLERY_FROM), "gallery")],
  ["a gallery when asked, from four", () => assert.equal(imageLayout(5, "gallery"), "gallery")],
  ["a hero when asked, from four", () => assert.equal(imageLayout(4, "hero"), "hero")],
  ["a hint that doesn't fit the count is ignored", () => {
    assert.equal(imageLayout(2, "hero"), "pair");
    assert.equal(imageLayout(3, "gallery"), "trio");
    assert.equal(imageLayout(1, "row"), "single");
  }],
  ["many pictures asked as a hero still make a gallery", () => assert.equal(imageLayout(12, "hero"), "gallery")],
  ["a list at any count, when every picture has its text", () =>
    [1, 3, 10].forEach((n) => assert.equal(imageLayout(n, "list", true), "list"))],
  ["a list without text is laid out by count", () => {
    assert.equal(imageLayout(3, "list"), "trio");
    assert.equal(imageLayout(5, "list", false), "row");
  }],
  ["the viewer asks Wikimedia for a 1280px copy", () =>
    assert.equal(largerImage(thumb), thumb.replace("/800px-", "/1280px-"))],
  ["...from either of its image hosts", () => {
    const other = thumb.replace("upload.", "thumb.").replace("/800px-", "/960px-");
    assert.equal(largerImage(other), other.replace("/960px-", "/1280px-"));
  }],
  ["a thumbnail address cut short gets its 960px copy back", () => {
    const cut = "https://thumb.wikimedia.org/wikipedia/commons/thumb/7/74/Taj_Mahal%2C_Agra%2C_India_edit2.jpg";
    assert.equal(completeThumb(cut), `${cut}/960px-Taj_Mahal%2C_Agra%2C_India_edit2.jpg`);
    const svg = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Map.svg";
    assert.equal(completeThumb(svg), `${svg}/960px-Map.svg.png`);
  }],
  ["whole addresses are left alone", () => {
    assert.equal(completeThumb(thumb), thumb);
    const original = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Taj_Mahal.jpg";
    assert.equal(completeThumb(original), original);
    assert.equal(completeThumb("abyss-image:abc.def"), "abyss-image:abc.def");
  }],
  ["no larger copy of other images or large thumbnails", () => {
    assert.equal(largerImage("abyss-image:abc.def"), null);
    assert.equal(largerImage("https://upload.wikimedia.org/wikipedia/commons/a/ab/Taj_Mahal.jpg"), null);
    assert.equal(largerImage(thumb.replace("/800px-", "/1920px-")), null);
  }],
];
for (const [name, check] of cases) {
  try {
    check();
  } catch (error) {
    error.message = `${name}: ${error.message}`;
    throw error;
  }
}
console.log(`image layout check: all ${cases.length} cases pass`);
