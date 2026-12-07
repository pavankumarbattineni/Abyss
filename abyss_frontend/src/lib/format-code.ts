/**
 * Artifact code laid out for reading: a page or component a model wrote on
 * a few long lines comes back indented, one statement per line (Prettier).
 *
 * For showing, copying and downloading only -- the stored artifact is never
 * rewritten (edits to it replace exact text, and the preview runs it as
 * written). Prettier loads on first use, in its own chunk. Code it can't
 * parse comes back unchanged, as does a Markdown document.
 */
import type { ArtifactType } from "@/types";

const PRINT_WIDTH = 100;

export async function formatCode(code: string, type: ArtifactType): Promise<string> {
  // A document reads as written; a spreadsheet's JSON is already one row per line.
  if (type === "markdown" || type === "spreadsheet" || !code.trim()) return code;
  try {
    const [prettier, html, babel, estree, postcss] = await Promise.all([
      import("prettier/standalone"),
      // A page's own <script> and <style> are formatted too: they need the JS and CSS plugins.
      type === "html" ? import("prettier/plugins/html") : null,
      import("prettier/plugins/babel"),
      import("prettier/plugins/estree"),
      type === "html" ? import("prettier/plugins/postcss") : null,
    ]);
    const plugins = [html, babel, estree, postcss].filter((plugin) => plugin !== null);
    return await prettier.format(code, {
      parser: type === "html" ? "html" : "babel",
      plugins,
      printWidth: PRINT_WIDTH,
    });
  } catch {
    return code;
  }
}
