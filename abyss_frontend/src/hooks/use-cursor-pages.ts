"use client";

import { useCallback, useState } from "react";

/**
 * Newer / Older paging over a cursor-paginated list (newest first): the
 * cursors of the pages visited so far, so Newer steps back. `reset` (a filter
 * changed) returns to the first page. The functions keep their identity.
 */
export function useCursorPages() {
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const older = useCallback((nextCursor: string) => setCursors((visited) => [...visited, nextCursor]), []);
  const newer = useCallback(() => setCursors((visited) => (visited.length > 1 ? visited.slice(0, -1) : visited)), []);
  const reset = useCallback(() => setCursors((visited) => (visited.length > 1 ? [undefined] : visited)), []);
  return {
    /** The current page's cursor (undefined: the first page). */
    cursor: cursors[cursors.length - 1],
    pageIndex: cursors.length - 1,
    older,
    newer,
    reset,
  };
}
