"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";

interface CursorPagerProps {
  /** 0-based index of the page shown (hooks/useCursorPages). */
  pageIndex: number;
  pageSize: number;
  /** Rows on this page. */
  shown: number;
  total: number;
  /** The next (older) page's cursor; null on the last page. */
  nextCursor: string | null;
  onNewer: () => void;
  onOlder: (nextCursor: string) => void;
  /** With these, a "Rows per page" choice (changing it starts again from the newest). */
  pageSizeOptions?: number[];
  onPageSizeChange?: (size: number) => void;
  className?: string;
}

/** Newer / Older for a newest-first list, with "Showing 21–40 of 312". */
export function CursorPager({
  pageIndex,
  pageSize,
  shown,
  total,
  nextCursor,
  onNewer,
  onOlder,
  pageSizeOptions,
  onPageSizeChange,
  className,
}: CursorPagerProps) {
  const from = shown ? pageIndex * pageSize + 1 : 0;
  const to = pageIndex * pageSize + shown;
  return (
    <nav aria-label="Pages" className={cn("flex flex-wrap items-center justify-end gap-x-4 gap-y-2 text-xs text-muted-foreground", className)}>
      <span className="whitespace-nowrap tabular-nums">
        Showing <span className="font-medium text-foreground">{from}–{to}</span> of{" "}
        <span className="font-medium text-foreground">{total}</span>
      </span>
      {pageSizeOptions && onPageSizeChange && (
        <label className="flex items-center gap-2 whitespace-nowrap">
          Rows per page
          <select
            value={pageSize}
            onChange={(event) => onPageSizeChange(Number(event.target.value))}
            className="h-7 cursor-pointer rounded-md border border-border bg-background px-2 text-xs text-foreground focus:ring-1 focus:ring-ring/30 focus:outline-none"
          >
            {pageSizeOptions.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </label>
      )}
      <span className="flex gap-1">
        <Button variant="outline" size="sm" disabled={pageIndex === 0} onClick={onNewer}>
          <ChevronLeft className="size-4" aria-hidden="true" /> Newer
        </Button>
        <Button variant="outline" size="sm" disabled={!nextCursor} onClick={() => nextCursor && onOlder(nextCursor)}>
          Older <ChevronRight className="size-4" aria-hidden="true" />
        </Button>
      </span>
    </nav>
  );
}
