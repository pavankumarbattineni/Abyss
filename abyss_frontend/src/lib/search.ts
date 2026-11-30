/**
 * Whether `text` matches what was typed in a search box: case-insensitive,
 * anywhere in the text, ignoring spaces around the query. An empty query
 * matches everything, so an unused search box hides nothing.
 */
export function matchesSearch(text: string, query: string): boolean {
  const needle = query.trim().toLowerCase();
  return !needle || text.toLowerCase().includes(needle);
}
